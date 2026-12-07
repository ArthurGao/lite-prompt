"""Fixtures for GitHub-source tests: a bare remote reached through a `file://` base."""

from pathlib import Path

import pytest

from tests.remotes import bare_remote
from tests.repo_builder import RepoBuilder


@pytest.fixture
def remote(tmp_path: Path, built: tuple[RepoBuilder, str]) -> tuple[RepoBuilder, Path]:
    """lite-rag's history served as "Owner/Lite-Rag" (stored lower-cased, as GitHub's names are
    case-insensitive) under tmp_path/remotes; (builder, bare repo)."""
    builder, _ = built
    return builder, bare_remote(tmp_path / "remotes", "owner", "lite-rag", builder)


@pytest.fixture
def remote_env(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], monkeypatch: pytest.MonkeyPatch
) -> tuple[RepoBuilder, Path]:
    """`remote`, with the environment the CLI reads: LITE_PROMPT_GITHUB_BASE and a cache under
    tmp_path/cache (the same places `settings_for(tmp_path)` names)."""
    monkeypatch.setenv("LITE_PROMPT_GITHUB_BASE", f"file://{tmp_path / 'remotes'}")
    monkeypatch.setenv("LITE_PROMPT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("LITE_PROMPT_GITHUB_TOKEN", raising=False)
    return remote
