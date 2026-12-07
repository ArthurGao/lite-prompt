"""`liteprompt serve --config` and `liteprompt view --config` (design §17). Every start here goes
through `--check` (a free loopback port, two requests, stop): if a refusal regressed, the test
fails instead of serving."""

import logging
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from typer.main import get_command
from typer.testing import CliRunner

from lite_prompt.assistant import Assistant, build_assistant
from lite_prompt.cli import app
from lite_prompt.deploy_config import DeployConfig
from lite_prompt.errors import SourceError
from lite_prompt.review import Reviewer, build_reviewer
from lite_prompt.server.run import TimedRefresh, served_settings
from lite_prompt.sources import Repos
from tests.fakes import recording_git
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


def test_serve_with_open_restores_the_visitor_list(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design §19.2: `[open] enabled` restores the visitor list at start, without network; a
    clone missing on disk is dropped from it, and a configured repo is never a visitor's."""
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    saved = tmp_path / "cache" / "visitors.json"
    saved.parent.mkdir(parents=True)
    saved.write_text(
        '[{"source": "other/gone", "ref": "HEAD", "last_opened": 1.0},'
        ' {"source": "owner/lite-rag", "ref": "HEAD", "last_opened": 2.0}]'
    )
    code, output = serve_check(tmp_path, static, SERVED + "\n[open]\nenabled = true\n")
    assert code == 0, output
    assert saved.read_text().strip() == "[]"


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


# The model review's config (design §18.3). Every [review] here forbids the subscription and
# paid channels, so even a mistake could not reach a model (AGENTS.md rule 8).
REVIEW_GATEWAY = """
[review]
max_calls_per_day = 7
[review.models]
backend = "gateway"
model = "claude-sub"
forbid_channels = ["subscription", "api"]
[review.models.backends.gateway]
type = "gateway"
api_key_env = "LITE_PROMPT_GATEWAY_TOKEN"
"""
REVIEW_LOCAL = """
[review]
max_calls_per_day = 7
[review.models]
backend = "ollama"
model = "qwen3:8b"
forbid_channels = ["subscription", "api"]
"""


def test_serve_refuses_a_review_config_lite_model_refuses(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    monkeypatch.delenv("LITE_PROMPT_GATEWAY_TOKEN", raising=False)
    code, output = serve_check(tmp_path, static, SERVED + REVIEW_GATEWAY)
    assert code == 2
    assert "the [review] model config cannot be used" in output
    assert "set LITE_PROMPT_GATEWAY_TOKEN" in output
    assert not (tmp_path / "cache").exists()  # refused before cloning anything


def test_view_refuses_a_bad_review_config(tmp_path: Path, static: Path) -> None:
    text = '[[repos]]\nsource = "owner/lite-rag"\n' + REVIEW_LOCAL.replace("ollama", "olama", 1)
    result = runner.invoke(
        app, ["view", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    assert result.exit_code == 2
    assert "unknown backend 'olama'" in result.output


def test_serve_builds_the_reviewer_under_the_cache_dir(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lite_prompt import cli

    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    built: list[Reviewer] = []

    def recording(*args: Any, **kwargs: Any) -> Reviewer:
        built.append(build_reviewer(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(cli, "build_reviewer", recording)
    code, output = serve_check(tmp_path, static, SERVED + REVIEW_LOCAL)
    assert code == 0, output
    [reviewer] = built
    assert reviewer.model_id == "ollama:qwen3:8b"
    assert reviewer._budget.limit == 7
    assert reviewer._budget.path == tmp_path / "cache" / "reviews" / "budget.json"


def test_no_review_config_imports_no_lite_model(tmp_path: Path) -> None:
    """`liteprompt view` starts as fast as before without `[review]` (design §18.3)."""
    path = config(tmp_path, '[[repos]]\nsource = "o/r"\n')
    code = (
        "import sys; from pathlib import Path; import lite_prompt.cli as cli; "
        f"assert cli._reviewer(cli.load_config(Path({path!r}))) is None; "
        "assert not [m for m in sys.modules if m.startswith(('lite_model', 'openai'))]"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr


def test_no_assist_config_imports_no_lite_model(tmp_path: Path) -> None:
    """Nor does a config without `[assist]` (design §20.3), in either mode."""
    path = config(tmp_path, '[[repos]]\nsource = "o/r"\n')
    code = (
        "import sys; from pathlib import Path; import lite_prompt.cli as cli; "
        f"settings = cli.load_config(Path({path!r})); "
        "assert cli._assistant(settings, served=False) is None; "
        "assert cli._assistant(settings, served=True) is None; "
        "assert not [m for m in sys.modules if m.startswith(('lite_model', 'openai'))]"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr


def test_the_timed_refresh_runs_its_after_pass_at_start_and_after_each_tick() -> None:
    """Served mode's review pass (design §18.3) runs when the refresh thread starts — long before
    the first timed fetch — then after each one; an error in it does not stop the refresh."""
    import threading

    calls: list[str] = []
    ran = threading.Event()

    def after() -> None:
        calls.append("pass")
        ran.set()
        raise RuntimeError("a failing pass must not stop the refresh")

    refresher = TimedRefresh(Repos(), every=3600, after=after)
    refresher.start()
    try:
        assert ran.wait(5)  # at start: the first tick is an hour away
    finally:
        refresher.stop()
    assert calls == ["pass"]
    ticked = TimedRefresh(Repos(), every=3600, after=after)
    ticked.tick()
    ticked._after()  # after a tick, as _run does; the error is logged, not raised
    assert calls == ["pass", "pass"]


# The assistant's config (design §20.3). Its model forbids the subscription and paid channels, as
# the review's above: even a mistake could not reach a model.
ASSIST_LOCAL = """
[assist]
calls_per_day = 9
[assist.models]
backend = "ollama"
model = "qwen3:8b"
forbid_channels = ["subscription", "api"]
"""
CODES = "owner:owner-code-0123456789abcdef,hm:hiring-code-ABCDEFGHIJ0123"


@pytest.mark.parametrize(
    "codes", [None, "", "owner:short-code", "Owner:owner-code-0123456789abcdef"]
)
def test_serve_refuses_assist_without_valid_codes(
    tmp_path: Path,
    static: Path,
    remote_env: object,
    monkeypatch: pytest.MonkeyPatch,
    codes: str | None,
) -> None:
    """A served config with `[assist]` and no valid code refuses to start; the message names
    the variable, never a value."""
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    if codes is None:
        monkeypatch.delenv("LITE_PROMPT_ASSIST_CODES", raising=False)
    else:
        monkeypatch.setenv("LITE_PROMPT_ASSIST_CODES", codes)
    code, output = serve_check(tmp_path, static, SERVED + ASSIST_LOCAL)
    assert code == 2
    assert "LITE_PROMPT_ASSIST_CODES is not usable" in output
    assert "owner-code" not in output and "short-code" not in output
    assert not (tmp_path / "cache").exists()  # refused before cloning anything


def test_serve_builds_the_assistant_with_codes_under_the_cache_dir(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lite_prompt import cli

    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", PROXY)
    monkeypatch.setenv("LITE_PROMPT_ASSIST_CODES", CODES)
    built: list[Assistant] = []

    def recording(*args: Any, **kwargs: Any) -> Assistant:
        built.append(build_assistant(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(cli, "build_assistant", recording)
    code, output = serve_check(tmp_path, static, SERVED + ASSIST_LOCAL)
    assert code == 0, output
    [assistant] = built
    assert assistant.model_id == "ollama:qwen3:8b"
    assert assistant.needs_code is True
    assert assistant.check("hiring-code-ABCDEFGHIJ0123", "203.0.113.7") == ("hm", 9)
    assert assistant._budget.path == tmp_path / "cache" / "assist" / "budget.json"


def test_view_builds_the_assistant_without_reading_codes(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Local mode never reads codes: an unusable variable does not stop `view`."""
    from lite_prompt import cli

    monkeypatch.setenv("LITE_PROMPT_ASSIST_CODES", "not usable")
    built: list[Assistant] = []

    def recording(*args: Any, **kwargs: Any) -> Assistant:
        built.append(build_assistant(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(cli, "build_assistant", recording)
    text = '[[repos]]\nsource = "owner/lite-rag"\n' + ASSIST_LOCAL
    result = runner.invoke(
        app, ["view", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    assert result.exit_code == 0, result.output
    [assistant] = built
    assert assistant.needs_code is False
    assert assistant.check(None, "127.0.0.1") == ("local", 9)


def test_view_refuses_a_bad_assist_config(tmp_path: Path, static: Path, remote_env: object) -> None:
    text = '[[repos]]\nsource = "owner/lite-rag"\n' + ASSIST_LOCAL.replace("ollama", "olama", 1)
    result = runner.invoke(
        app, ["view", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    assert result.exit_code == 2
    assert "the [assist] model config cannot be used" in result.output
    assert "unknown backend 'olama'" in result.output
    assert not (tmp_path / "cache").exists()  # refused before cloning anything


def test_a_model_key_under_any_name_never_reaches_git(
    tmp_path: Path, static: Path, remote_env: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design §20.3: the keys `[review]` / `[assist]` name (`api_key_env`) are kept from every
    git call, as LITE_PROMPT_* are: a local repo's clean filter would see them otherwise."""
    from lite_prompt import git

    monkeypatch.setattr(git, "_HIDDEN", frozenset())  # restored after the test
    envs = tmp_path / "git-env.log"
    exe, calls = recording_git(tmp_path, f'env >> "{envs}"')
    monkeypatch.setenv("LITE_PROMPT_GIT", exe)
    monkeypatch.setenv("MY_GATEWAY_TOKEN", "gateway-FAKE-0123")
    monkeypatch.setenv("MY_REVIEW_KEY", "review-FAKE-0123")
    keyed = '\n[{section}.models.backends.local]\ntype = "ollama"\napi_key_env = "{env}"\n'
    text = (
        '[[repos]]\nsource = "owner/lite-rag"\n'
        + REVIEW_LOCAL.replace('backend = "ollama"', 'backend = "local"')
        + keyed.format(section="review", env="MY_REVIEW_KEY")
        + ASSIST_LOCAL.replace('backend = "ollama"', 'backend = "local"')
        + keyed.format(section="assist", env="MY_GATEWAY_TOKEN")
    )
    result = runner.invoke(
        app, ["view", "--config", config(tmp_path, text), "--check", "--static", str(static)]
    )
    assert result.exit_code == 0, result.output
    assert "clone" in calls.read_text()  # git ran, with the environment logged
    logged = envs.read_text()
    assert "PATH=" in logged
    for name, value in (("MY_GATEWAY_TOKEN", "gateway-FAKE"), ("MY_REVIEW_KEY", "review-FAKE")):
        assert name not in logged and value not in logged
