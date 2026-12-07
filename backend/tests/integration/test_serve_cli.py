"""`liteprompt serve --config` and `liteprompt view --config` (design §17). Every start here goes
through `--check` (a free loopback port, two requests, stop): if a refusal regressed, the test
fails instead of serving."""

import logging
import time
from pathlib import Path

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from lite_prompt.cli import app
from lite_prompt.deploy_config import DeployConfig
from lite_prompt.errors import SourceError
from lite_prompt.server.run import TimedRefresh, served_settings
from lite_prompt.sources import Repos
from tests.remotes import advance, age, clone_dir, settings_for
from tests.repo_builder import RepoBuilder

runner = CliRunner()
PROXY = "p" * 32
SERVED = """mode = "served"
public_origin = "https://prompts.example.org"

[[repos]]
source = "Owner/Lite-Rag"
"""


def config(tmp_path: Path, text: str = SERVED) -> str:
    path = tmp_path / "lite-prompt.toml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def serve_check(tmp_path: Path, static: Path, text: str = SERVED) -> tuple[int, str]:
    result = runner.invoke(
        app, ["serve", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    return result.exit_code, result.output


def test_serve_check(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    code, output = serve_check(tmp_path, static)
    assert code == 0, output
    assert "serve check: / 200, /api/health 200" in output
    assert (clone_dir(tmp_path) / ".git").is_dir()


@pytest.mark.parametrize("secret", [None, "", "p" * 31])
def test_serve_refuses_without_a_proxy_secret(
    tmp_path: Path,
    static: Path,
    remote_env: object,
    monkeypatch: pytest.MonkeyPatch,
    secret: str | None,
) -> None:
    if secret is None:
        monkeypatch.delenv("LITE_PROMPT_PROXY_SECRET", raising=False)
    else:
        monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", secret)
    code, output = serve_check(tmp_path, static)
    assert code == 2
    assert "LITE_PROMPT_PROXY_SECRET" in output and "32" in output
    assert not (tmp_path / "cache").exists()  # refused before cloning anything


def test_serve_refuses_without_public_origin(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    code, output = serve_check(tmp_path, static, SERVED.replace("public_origin", "# public_origin"))
    assert code == 2
    assert "public_origin" in output


def test_serve_refuses_a_local_mode_config(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    code, output = serve_check(tmp_path, static, SERVED.replace('"served"', '"local"'))
    assert code == 2
    assert 'mode = "served"' in output


def test_serve_refuses_local_paths(
    tmp_path: Path,
    static: Path,
    built: tuple[RepoBuilder, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    text = SERVED.replace("Owner/Lite-Rag", str(built[0].root))
    code, output = serve_check(tmp_path, static, text)
    assert code == 2
    assert "GitHub sources only" in output


def test_serve_binds_the_container_interface_by_default() -> None:
    serve = get_command(app).commands["serve"]  # type: ignore[attr-defined]
    defaults = {p.name: p.default for p in serve.params}
    assert (defaults["host"], defaults["port"]) == ("0.0.0.0", 8780)


def test_served_settings_table() -> None:
    served = DeployConfig.model_validate(
        {"mode": "served", "public_origin": "https://a.org", "repos": [{"source": "o/r"}]}
    )
    assert served_settings(served, {"LITE_PROMPT_PROXY_SECRET": PROXY}).public_origin == (
        "https://a.org"
    )
    with pytest.raises(SourceError, match="LITE_PROMPT_PROXY_SECRET"):
        served_settings(served, {})
    with pytest.raises(SourceError, match='mode = "served"'):
        served_settings(served.model_copy(update={"mode": "local"}), {})


def test_view_config_opens_the_listed_repos(
    tmp_path: Path, static: Path, remote_env: object, built: tuple[RepoBuilder, str]
) -> None:
    text = f'[[repos]]\nsource = "owner/lite-rag"\n\n[[repos]]\nsource = "{built[0].root}"\n'
    result = runner.invoke(
        app, ["view", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    assert result.exit_code == 0, result.output
    assert "view check: / 200, /api/health 200" in result.output
    assert (clone_dir(tmp_path) / ".git").is_dir()


def test_view_github_source(tmp_path: Path, static: Path, remote_env: object) -> None:
    result = runner.invoke(app, ["view", "Owner/Lite-Rag", "--check", "--static", str(static)])
    assert result.exit_code == 0, result.output
    assert (clone_dir(tmp_path) / ".git").is_dir()


def test_view_config_still_refuses_non_loopback(tmp_path: Path, static: Path) -> None:
    path = config(tmp_path, '[[repos]]\nsource = "owner/lite-rag"\n')
    args = ["view", "--config", path, "--host", "0.0.0.0", "--check", "--static", str(static)]
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "loopback only" in result.output


def test_timed_refresh_tick_fetches_github_repos(
    tmp_path: Path, remote_env: tuple[RepoBuilder, Path]
) -> None:
    builder, bare = remote_env
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    second = advance(builder, bare, "Hi\n")
    age(clone_dir(tmp_path), 120)
    TimedRefresh(repos, every=600).tick()
    assert repos.get(repo_id).sha == second


def test_timed_refresh_logs_failures_and_keeps_going(
    tmp_path: Path, remote_env: tuple[RepoBuilder, Path], caplog: pytest.LogCaptureFixture
) -> None:
    _, bare = remote_env
    repos = Repos(github=settings_for(tmp_path))
    repos.open_github("owner/lite-rag")
    bare.rename(bare.with_name("gone.git"))
    age(clone_dir(tmp_path), 120)
    with caplog.at_level(logging.WARNING):
        TimedRefresh(repos, every=600).tick()
    assert "timed refresh" in caplog.text
    assert "repository not found or no access" in caplog.text


class CountingRefresh(TimedRefresh):
    ticks = 0

    def tick(self) -> None:
        self.ticks += 1


def test_timed_refresh_runs_every_interval_until_stopped() -> None:
    refresher = CountingRefresh(Repos(), every=0.05)
    thread = refresher.start()
    time.sleep(0.02)
    assert refresher.ticks == 0  # the first tick waits a full interval
    time.sleep(0.4)
    refresher.stop()
    thread.join(2)
    assert not thread.is_alive()
    assert refresher.ticks >= 2
