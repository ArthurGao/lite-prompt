"""Starting the viewer: `liteprompt view`, `liteprompt serve` and their `--check` (design §13,
§14, §17).

Local mode binds loopback only. Served mode binds the container's interface, but only with its
guard settings (public origin + proxy secret, checked before anything else) and a timed refresh.

Adapted from lite-eval `server/run.py`; uvicorn is verified there for
`Server(Config(app)).run(sockets=[...])`, `Server.started` and `Server.should_exit`.
"""

import logging
import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import httpx2
import uvicorn
from fastapi import FastAPI

from lite_prompt.assistant import Assistant
from lite_prompt.deploy_config import DeployConfig
from lite_prompt.errors import LitePromptError, SourceError
from lite_prompt.history import History
from lite_prompt.review import Reviewer
from lite_prompt.server.app import create_app
from lite_prompt.server.guard import MIN_PROXY_SECRET, PROXY_HEADER, Served, is_loopback
from lite_prompt.sources import Repos
from lite_prompt.visitors import Visitors

STATIC_DIR = Path(__file__).parent / "static"
PROXY_SECRET_ENV = "LITE_PROMPT_PROXY_SECRET"
log = logging.getLogger("lite_prompt.server")


def served_settings(config: DeployConfig, environ: Mapping[str, str]) -> Served:
    """Served mode's guard settings; refuses unless the config is a served one (the config
    itself requires its public origin) and the environment has the proxy secret (design §17.1)."""
    if config.mode != "served" or config.public_origin is None:
        raise SourceError('`liteprompt serve` needs a config with mode = "served"')
    try:
        return Served(
            config.public_origin,
            environ.get(PROXY_SECRET_ENV, ""),
            cors_origin=config.cors_origin,
        )
    except ValueError:  # the secret's length: the origin was validated with the config
        raise SourceError(
            f"served mode needs {PROXY_SECRET_ENV} (at least {MIN_PROXY_SECRET} characters) in "
            "the environment: the proxy in front adds it to every request"
        ) from None


class TimedRefresh:
    """Served mode's fetch of every pinned GitHub repo each `every` seconds (design §17.1; a
    visitor's repo is fetched only when opened again, §19.2); a failure is logged and the
    cached snapshot stays."""

    def __init__(
        self, repos: Repos, every: float, after: Callable[[], object] | None = None
    ) -> None:
        """`after`: runs once at start and after each tick (served mode's review pass)."""
        self.repos = repos
        self.every = every
        self.after = after
        self._stop = threading.Event()

    def tick(self) -> None:
        for repo_id in self.repos.github_ids():
            try:
                self.repos.refresh(repo_id)  # skipped when a page refreshed it a moment ago
            except LitePromptError as exc:
                log.warning("timed refresh of %s failed: %s", repo_id, exc.public())

    def _after(self) -> None:
        if self.after is None:
            return
        try:
            self.after()
        except Exception:  # the pass must not stop the timed refresh
            log.exception("the background pass after a timed refresh failed")

    def _run(self) -> None:
        self._after()
        while not self._stop.wait(self.every):
            self.tick()
            self._after()

    def start(self) -> threading.Thread:
        thread = threading.Thread(target=self._run, name="timed-refresh", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()


def review_pass(repos: Repos, history: History) -> None:
    """Served mode's model review (design §18.3): each pinned repo's current snapshot submits
    its uncertain prompts in code — never a visitor's repo (§19.2: the owner's subscription is
    not spent on it). Run by the timed refresh only, never by a request."""
    for summary in repos.list():
        if not summary.pinned:
            continue
        try:
            detail = repos.get(summary.repo_id)
            history.request_reviews(repos.snapshot(detail.repo_id, detail.sha))
        except LitePromptError as exc:
            log.warning("review pass over %s failed: %s", summary.repo_id, exc.public())


@contextmanager
def _timed_refresh(
    repos: Repos, every: float | None, after: Callable[[], object] | None = None
) -> Iterator[None]:
    """A TimedRefresh running while the block runs; nothing when `every` is None."""
    if not every:
        yield
        return
    refresher = TimedRefresh(repos, every, after)
    refresher.start()
    try:
        yield
    finally:
        refresher.stop()


def check_host(host: str) -> str:
    """The viewer listens on loopback only (design §13); anything else is refused before binding."""
    if not is_loopback(host):
        raise SourceError(
            f"the viewer binds loopback only (127.0.0.1, ::1, localhost), not {host!r}"
        )
    return host


def base_url(host: str, port: int) -> str:
    return f"http://{host}:{port}" if ":" not in host else f"http://[{host}]:{port}"


def _origins(host: str, port: int) -> set[str]:
    hosts = {host, "127.0.0.1", "localhost"} if host in ("127.0.0.1", "localhost") else {host}
    return {base_url(h, port) for h in hosts}


@contextmanager
def _viewer(
    repos: Repos,
    host: str,
    port: int,
    static_dir: Path,
    served: Served | None = None,
    reviewer: Reviewer | None = None,
    visitors: Visitors | None = None,
    assistant: Assistant | None = None,
) -> Iterator[tuple[uvicorn.Server, socket.socket]]:
    """Bound and ready to run. Local mode (`served` None) refuses a non-loopback host before
    binding; served mode binds any host, its guard requiring the proxy secret on every request.
    `reviewer`: the model review of uncertain prompts in code (design §18.3), or None.
    `assistant`: the prompt assistant (design §20), or None."""
    if served is None:
        check_host(host)
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as sock:
        # a restart right after Ctrl-C must not wait out TIME_WAIT; a live listener still refuses
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            sock.listen(128)  # connections queue from here, before uvicorn starts serving
        except OSError as exc:
            raise SourceError(f"cannot listen on {host}:{port}: {exc.strerror}") from exc
        app = create_app(
            repos,
            token=secrets.token_urlsafe(32),
            static_dir=static_dir,
            origins=_origins(host, sock.getsockname()[1]),
            served=served,
            reviewer=reviewer,
            review_on_build=served is None,  # served mode: the background pass submits
            visitors=visitors,
            assistant=assistant,
        )
        yield uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off")), sock


def serve(
    repos: Repos,
    host: str,
    port: int,
    static_dir: Path,
    on_listening: Callable[[], object] | None = None,
    *,
    served: Served | None = None,
    refresh_every: float | None = None,
    reviewer: Reviewer | None = None,
    visitors: Visitors | None = None,
    assistant: Assistant | None = None,
) -> None:
    """Run the viewer until interrupted; `on_listening` runs once the socket accepts
    connections (opening the browser earlier could show a refused connection). `refresh_every`
    (seconds) starts the timed refresh of GitHub repos; in served mode with a reviewer it also
    runs the review pass, at start and after each refresh (design §18.3). `visitors`: served
    mode's open box (design §19). `assistant`: the prompt assistant (design §20)."""
    viewer = _viewer(repos, host, port, static_dir, served, reviewer, visitors, assistant)
    with viewer as (server, sock):
        app = server.config.app
        assert isinstance(app, FastAPI)
        history: History = app.state.history
        after = (lambda: review_pass(repos, history)) if served and reviewer else None
        with _timed_refresh(repos, refresh_every, after):
            if on_listening is not None:
                on_listening()
            server.run(sockets=[sock])


def check(repos: Repos, static_dir: Path, served: Served | None = None) -> dict[str, int]:
    """Start on a free loopback port, GET / and /api/health, stop. Served mode: `/` as the
    proxy sends it (public Host, proxy secret), `/api/health` as the container's probe does."""
    page_headers: dict[str, str] = {}
    if served is not None:
        page_headers = {
            "host": "{}:{}".format(*served.host),
            PROXY_HEADER: served.proxy_secret,
        }
    with _viewer(repos, "127.0.0.1", 0, static_dir, served) as (server, sock):
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if time.monotonic() > deadline or not thread.is_alive():
                    raise SourceError("the viewer did not start within 10 s")
                time.sleep(0.02)
            base = base_url("127.0.0.1", sock.getsockname()[1])
            with httpx2.Client(timeout=10) as client:
                return {
                    "/": client.get(base + "/", headers=page_headers).status_code,
                    "/api/health": client.get(base + "/api/health").status_code,
                }
        finally:
            server.should_exit = True
            thread.join(10)
