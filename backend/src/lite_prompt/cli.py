"""The `liteprompt` command line. Thin: parses arguments and calls the package.

Exit codes: 0 ok, 2 a source, setting or environment that cannot be used (never a traceback).
"""

import functools
import os
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from lite_prompt import __version__
from lite_prompt.errors import LitePromptError
from lite_prompt.git import ensure_git
from lite_prompt.server import run as server_run
from lite_prompt.sources import Repos

app = typer.Typer(name="liteprompt", add_completion=False, no_args_is_help=False)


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


@app.command()
@_errors
def view(
    source: Annotated[
        Path | None, typer.Argument(help="A local git repository (GitHub sources come later).")
    ] = None,
    ref: Annotated[str, typer.Option(help="The commit-ish whose history is shown.")] = "HEAD",
    host: Annotated[str, typer.Option(help="Loopback address to listen on.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8780,
    check: Annotated[
        bool, typer.Option("--check", help="Start on a free port, request / and /api/health, exit.")
    ] = False,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the page in a browser.")
    ] = True,
    static: Annotated[
        Path | None, typer.Option(hidden=True, help="Built frontend to serve.")
    ] = None,
) -> None:
    """Serve the viewer for one repository (loopback only)."""
    server_run.check_host(host)
    executable = os.environ.get("LITE_PROMPT_GIT", "git")
    ensure_git(executable)
    repos = Repos(git_executable=executable)
    if source is not None:
        repos.open_local(source, ref)
    static_dir = static or server_run.STATIC_DIR
    if check:
        codes = server_run.check(repos, static_dir)
        typer.echo(f"view check: / {codes['/']}, /api/health {codes['/api/health']}")
        if set(codes.values()) != {200}:
            raise LitePromptError("the page is not built: run scripts/build_frontend.py")
        return
    url = server_run.base_url(host, port) + "/"
    typer.echo(f"lite-prompt on {url}  (Ctrl-C stops)")
    on_listening = functools.partial(webbrowser.open, url) if open_browser else None
    server_run.serve(repos, host, port, static_dir, on_listening)
