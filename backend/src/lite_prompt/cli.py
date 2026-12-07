"""The `liteprompt` command line. Thin: parses arguments and calls the package.

Exit codes: 0 ok, 2 a source, setting or environment that cannot be used (never a traceback).
"""

import functools
import logging
import os
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from lite_prompt import __version__
from lite_prompt.assistant import Assistant, build_assistant
from lite_prompt.deploy_config import DeployConfig, load_codes, load_config, secret_env_names
from lite_prompt.errors import LitePromptError, SourceError
from lite_prompt.git import ensure_git, hide_from_git
from lite_prompt.github import cache_root
from lite_prompt.repo_config import DEFAULTS, with_overrides
from lite_prompt.review import Reviewer, build_reviewer
from lite_prompt.server import run as server_run
from lite_prompt.server.guard import Served
from lite_prompt.sources import Repos
from lite_prompt.visitors import Visitors

app = typer.Typer(name="liteprompt", add_completion=False, no_args_is_help=False)

ConfigOption = Annotated[
    Path | None,
    typer.Option("--config", help="A deploy config (lite-prompt.toml) listing the repos to open."),
]
CheckOption = Annotated[
    bool, typer.Option("--check", help="Start on a free port, request / and /api/health, exit.")
]
StaticOption = Annotated[Path | None, typer.Option(hidden=True, help="Built frontend to serve.")]


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Print the version.")
    ] = False,
) -> None:
    """Read-only viewer for the AI prompts in a git repository."""


def _errors[**P](command: Callable[P, None]) -> Callable[P, None]:
    @functools.wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> None:
        try:
            command(*args, **kwargs)
        except LitePromptError as exc:
            typer.echo(f"error: {exc.public()}", err=True)
            raise typer.Exit(2) from None

    return wrapper


def rule_overrides(
    include: list[str] | None, exclude: list[str] | None, tag_pattern: str | None
) -> dict[str, object]:
    """The discovery keys given on the command line (design §7), validated now so a bad glob is
    an exit 2 before anything starts."""
    given: dict[str, object] = {
        key: value
        for key, value in (("include", include), ("exclude", exclude), ("tag_pattern", tag_pattern))
        if value
    }
    try:
        with_overrides(DEFAULTS, given)
    except ValueError as exc:
        raise SourceError(f"bad discovery option: {exc}") from exc
    return given


def _repos(rules: dict[str, object] | None = None) -> Repos:
    executable = os.environ.get("LITE_PROMPT_GIT", "git")
    ensure_git(executable)
    return Repos(git_executable=executable, rule_overrides=rules)


def _reviewer(config: DeployConfig | None) -> Reviewer | None:
    """The model review a config's `[review]` asks for (design §18.3), its verdicts and budget
    under the cache root; None without one (and lite-model is never imported)."""
    if config is None or config.review is None:
        return None
    return build_reviewer(
        config.review.models,
        cache_root() / "reviews",
        max_calls_per_day=config.review.max_calls_per_day,
    )


def _assistant(config: DeployConfig | None, served: bool) -> Assistant | None:
    """The prompt assistant a config's `[assist]` asks for (design §20.3), its budgets and
    answers under the cache root; None without one (and lite-model is never imported). Served
    mode reads the access codes from the environment and refuses to start without a valid one;
    local mode never reads them."""
    if config is None or config.assist is None:
        return None
    codes = load_codes(config.assist, os.environ) if served else None
    return build_assistant(config.assist, cache_root() / "assist", codes)


def _hide_model_keys(config: DeployConfig | None) -> None:
    """Keep the model keys the config names from every git call (design §20.3); after the
    model clients are built (a bad config is refused there), before any git call."""
    if config is not None:
        hide_from_git(secret_env_names(config))


def _check(name: str, repos: Repos, static_dir: Path, served: Served | None) -> None:
    codes = server_run.check(repos, static_dir, served)
    typer.echo(f"{name} check: / {codes['/']}, /api/health {codes['/api/health']}")
    if set(codes.values()) != {200}:
        raise LitePromptError("the page is not built: run scripts/build_frontend.py")


@app.command()
@_errors
def view(
    source: Annotated[
        str | None, typer.Argument(help="A local git repository or a GitHub owner/repo.")
    ] = None,
    ref: Annotated[str, typer.Option(help="The commit-ish whose history is shown.")] = "HEAD",
    config: ConfigOption = None,
    host: Annotated[str, typer.Option(help="Loopback address to listen on.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8780,
    check: CheckOption = False,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the page in a browser.")
    ] = True,
    static: StaticOption = None,
    include: Annotated[
        list[str] | None, typer.Option(help="Discovery glob (repeatable); replaces include.")
    ] = None,
    exclude: Annotated[
        list[str] | None, typer.Option(help="Discovery glob (repeatable); replaces exclude.")
    ] = None,
    tag_pattern: Annotated[
        str | None, typer.Option(help="Release tags to mark (glob), e.g. 'v*'.")
    ] = None,
) -> None:
    """Serve the viewer for one repository, or the repos a config lists (loopback only).
    --include / --exclude / --tag-pattern override the repo's .lite-prompt.toml for local repos."""
    server_run.check_host(host)
    settings = load_config(config) if config is not None else None
    reviewer = _reviewer(settings)  # a bad [review] stops here, before any clone
    assistant = _assistant(settings, served=False)  # so does a bad [assist]
    _hide_model_keys(settings)
    repos = _repos(rule_overrides(include, exclude, tag_pattern))
    if settings is not None:
        for entry in settings.repos:
            repos.open_source(entry.source, entry.ref)
    if source is not None:
        repos.open_source(source, ref)
    static_dir = static or server_run.STATIC_DIR
    if check:
        _check("view", repos, static_dir, None)
        return
    url = server_run.base_url(host, port) + "/"
    typer.echo(f"lite-prompt on {url}  (Ctrl-C stops)")
    on_listening = functools.partial(webbrowser.open, url) if open_browser else None
    server_run.serve(
        repos, host, port, static_dir, on_listening, reviewer=reviewer, assistant=assistant
    )


@app.command()
@_errors
def serve(
    config: Annotated[Path, typer.Option("--config", help="The deploy config (lite-prompt.toml).")],
    host: Annotated[str, typer.Option(help="Address to listen on (the container's).")] = "0.0.0.0",
    port: Annotated[int, typer.Option(help="Port to listen on (not published).")] = 8780,
    check: CheckOption = False,
    static: StaticOption = None,
) -> None:
    """Serve the configured GitHub repos behind a proxy (served mode, design §17)."""
    settings = load_config(config)  # a served config: a public origin, GitHub sources only
    # refused before any clone or bind: no served mode without the proxy in front
    served = server_run.served_settings(settings, os.environ)
    reviewer = _reviewer(settings)  # a bad [review] stops the start too
    assistant = _assistant(settings, served=True)  # and `[assist]` without a valid code
    _hide_model_keys(settings)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    repos = _repos()
    for entry in settings.repos:
        repos.open_github(entry.source, entry.ref)
    visitors = None
    if settings.open.enabled:  # visitors open public GitHub repos (design §19)
        visitors = Visitors(repos, settings.open)
        visitors.restore()  # after the configured repos: a configured one is never a visitor's
    static_dir = static or server_run.STATIC_DIR
    if check:
        _check("serve", repos, static_dir, served)
        return
    typer.echo(f"lite-prompt serving {served.public_origin} on {host}:{port}")
    server_run.serve(
        repos,
        host,
        port,
        static_dir,
        served=served,
        refresh_every=settings.refresh_minutes * 60,
        reviewer=reviewer,
        visitors=visitors,
        assistant=assistant,
    )
