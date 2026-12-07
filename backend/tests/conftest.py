"""Every test runs with an empty git configuration of its own, so the owner's ~/.gitconfig
(aliases, pagers, signing, default branch) never changes what git prints or does (backend
AGENTS.md rule 3), and no GitHub source reaches the network. Shared fixtures: a one-commit
repo and a stand-in frontend build."""

from pathlib import Path

import pytest

from lite_prompt.tokens import FakeCounter
from tests.repo_builder import RepoBuilder


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "timing: asserts a wall-clock bound from the design (deselect: -m 'not timing')"
    )


@pytest.fixture(autouse=True)
def git_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig").write_text("")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return home


@pytest.fixture(autouse=True)
def no_tokenizer_download(monkeypatch: pytest.MonkeyPatch) -> None:
    """Apps built in tests count tokens with FakeCounter: tiktoken's first use downloads its
    encoding, and tests never touch the network (AGENTS.md rule 8). tests/unit/test_tokens.py
    covers the real counter with the download blocked."""
    monkeypatch.setattr("lite_prompt.tokens.default_counter", FakeCounter)


@pytest.fixture(autouse=True)
def no_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test can reach github.com (AGENTS.md rule 8): GitHub sources resolve under a
    `file://` directory that does not exist, so a clone a test did not plan fails at once,
    locally. A test that serves bare repos sets its own base afterwards (`remote_env`,
    `settings_for`), and one that checks the default deletes the variable."""
    monkeypatch.setenv("LITE_PROMPT_GITHUB_BASE", f"file://{tmp_path / 'no-github'}")


@pytest.fixture
def built(tmp_path: Path) -> tuple[RepoBuilder, str]:
    """A repo named lite-rag with one commit of prompts/a.j2; (builder, sha)."""
    builder = RepoBuilder(tmp_path / "lite-rag")
    builder.write("prompts/a.j2", "Hello {{ name }}\n")
    return builder, builder.commit("first")


@pytest.fixture
def static(tmp_path: Path) -> Path:
    """A minimal frontend build: an index.html with a <head>."""
    path = tmp_path / "static"
    path.mkdir()
    (path / "index.html").write_text("<html><head></head><body>viewer</body></html>")
    return path
