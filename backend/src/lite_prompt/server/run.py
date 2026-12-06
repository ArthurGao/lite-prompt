"""Starting the viewer: `liteprompt view` and `liteprompt view --check` (design §13, §14).

Adapted from lite-eval `server/run.py`; uvicorn is verified there for
`Server(Config(app)).run(sockets=[...])`, `Server.started` and `Server.should_exit`.
"""

import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx2
import uvicorn

from lite_prompt.errors import SourceError
from lite_prompt.server.app import create_app
from lite_prompt.server.guard import is_loopback
from lite_prompt.sources import Repos

STATIC_DIR = Path(__file__).parent / "static"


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
    repos: Repos, host: str, port: int, static_dir: Path
) -> Iterator[tuple[uvicorn.Server, socket.socket]]:
    family = socket.AF_INET6 if ":" in check_host(host) else socket.AF_INET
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
        )
        yield uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="off")), sock


def serve(
    repos: Repos,
    host: str,
    port: int,
    static_dir: Path,
    on_listening: Callable[[], object] | None = None,
) -> None:
    """Run the viewer until interrupted; `on_listening` runs once the socket accepts
    connections (opening the browser earlier could show a refused connection)."""
    with _viewer(repos, host, port, static_dir) as (server, sock):
        if on_listening is not None:
            on_listening()
        server.run(sockets=[sock])


def check(repos: Repos, static_dir: Path) -> dict[str, int]:
    """Start on a free loopback port, GET / and /api/health, stop."""
    with _viewer(repos, "127.0.0.1", 0, static_dir) as (server, sock):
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
                return {p: client.get(base + p).status_code for p in ("/", "/api/health")}
        finally:
            server.should_exit = True
            thread.join(10)
