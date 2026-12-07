import socket
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from lite_prompt import __version__
from lite_prompt.cli import app
from lite_prompt.errors import SourceError
from lite_prompt.server.run import _viewer, check, check_host
from lite_prompt.sources import Repos
from tests.fakes import fake_git
from tests.repo_builder import RepoBuilder

runner = CliRunner()


@pytest.fixture
def repo(built: tuple[RepoBuilder, str]) -> Path:
    return built[0].root


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == __version__


def test_view_rejects_non_loopback(tmp_path: Path, static: Path) -> None:
    # --check: if the refusal ever regressed, the test fails fast instead of serving on 0.0.0.0
    result = runner.invoke(
        app, ["view", str(tmp_path), "--host", "0.0.0.0", "--check", "--static", str(static)]
    )
    assert result.exit_code == 2
    assert "loopback only" in result.output


def test_view_bad_source(tmp_path: Path, static: Path) -> None:
    result = runner.invoke(
        app, ["view", str(tmp_path / "missing"), "--check", "--static", str(static)]
    )
    assert result.exit_code == 2
    assert "does not exist" in result.output


def test_view_port_in_use(repo: Path, static: Path) -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        result = runner.invoke(
            app, ["view", str(repo), "--port", str(port), "--no-open", "--static", str(static)]
        )
    assert result.exit_code == 2
    assert f"cannot listen on 127.0.0.1:{port}" in result.output
    assert "Traceback" not in result.output


def test_default_port() -> None:
    view = get_command(app).commands["view"]  # type: ignore[attr-defined]
    assert {p.name: p.default for p in view.params}["port"] == 8780


def test_check_host_table() -> None:
    for host in ("127.0.0.1", "::1", "localhost"):
        assert check_host(host) == host
    for host in ("0.0.0.0", "::", "192.168.1.10", "example.com"):
        with pytest.raises(SourceError, match="loopback only"):
            check_host(host)


def test_serve_refuses_before_binding(static: Path) -> None:
    """`serve` binds through `_viewer`; tested there so a regression fails instead of serving."""
    port = free_port()
    with (
        pytest.raises(SourceError, match="loopback only"),
        _viewer(Repos(), "0.0.0.0", port, static),
    ):
        pass
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))  # nothing was bound or leaked


def test_check_serves_page_and_health(repo: Path, static: Path) -> None:
    repos = Repos()
    repos.open_local(repo)
    assert check(repos, static) == {"/": 200, "/api/health": 200}


def test_view_check_command(repo: Path, static: Path) -> None:
    result = runner.invoke(app, ["view", str(repo), "--check", "--static", str(static)])
    assert result.exit_code == 0, result.output
    assert "/ 200, /api/health 200" in result.output


def test_git_too_old_exits_2(
    tmp_path: Path, repo: Path, static: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_GIT", fake_git(tmp_path, "oldgit", 'echo "git version 2.39.0"'))
    result = runner.invoke(app, ["view", str(repo), "--check", "--static", str(static)])
    assert result.exit_code == 2
    assert "2.40" in result.output


def test_git_failure_message_matches_the_api(
    tmp_path: Path, repo: Path, static: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CLI shows what the API shows for a git failure: git's first stderr line, redacted."""
    leak = "fatal: unable to access 'https://user:s3cret@github.com/x/y.git/'"
    # answers --version (the startup check), fails everything else
    body = (
        '[ "$1" = "--version" ] && echo "git version 2.55.0" && exit 0\n'
        f'echo "{leak}" >&2; exit 128'
    )
    monkeypatch.setenv("LITE_PROMPT_GIT", fake_git(tmp_path, "leakgit", body))
    result = runner.invoke(app, ["view", str(repo), "--check", "--static", str(static)])
    assert result.exit_code == 2
    assert "fatal: unable to access 'https://***@github.com/x/y.git/'" in result.output


def test_rule_overrides_from_the_command_line() -> None:
    from lite_prompt.cli import rule_overrides

    assert rule_overrides(None, None, None) == {}
    assert rule_overrides(["a/**", "b/**"], None, "rel-*") == {
        "include": ["a/**", "b/**"],
        "tag_pattern": "rel-*",
    }
    assert rule_overrides(None, ["x/**"], None) == {"exclude": ["x/**"]}
