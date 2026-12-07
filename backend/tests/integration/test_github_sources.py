"""GitHub sources against local bare repos (design §6, P4 acceptance)."""

import logging
import subprocess
import threading
from pathlib import Path

import pytest

from lite_prompt import sources
from lite_prompt.errors import FetchFailed, SourceError
from lite_prompt.sources import Repos, repo_id_for
from tests.fakes import fake_git, recording_git
from tests.remotes import (
    SECRET,
    advance,
    age,
    clone_dir,
    objects,
    offline_git,
    settings_for,
)
from tests.repo_builder import RepoBuilder


def test_open_clones_partially_without_checkout(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    _, sha = built
    detail = Repos(github=settings_for(tmp_path)).open_github("Owner/Lite-Rag")
    assert (detail.kind, detail.source, detail.name) == (
        "github",
        "github.com/owner/lite-rag",
        "lite-rag",
    )
    assert (detail.sha, detail.branch, detail.ref) == (sha, "main", "HEAD")
    assert detail.repo_id == repo_id_for("github.com/owner/lite-rag")
    clone = clone_dir(tmp_path)
    assert sorted(p.name for p in clone.iterdir()) == [".git"]  # never checked out
    assert objects(clone, "commit") == 1
    assert objects(clone, "blob") == 0  # blobs come on demand only
    # listing a tree (what discovery does) needs no blob
    assert offline_git(clone, "ls-tree", "-r", "--name-only", sha).split() == ["prompts/a.j2"]
    assert objects(clone, "blob") == 0
    assert not list(clone.parent.glob(".lite-rag.partial"))


def test_reads_fetch_blobs_with_the_clone_settings(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    """Reads in a cache clone run with its transports, so a blob is fetched on demand."""
    _, sha = built
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    assert repos.git(repo_id).run("cat-file", "-p", f"{sha}:prompts/a.j2") == "Hello {{ name }}\n"
    assert objects(clone_dir(tmp_path), "blob") == 1


def test_refresh_fetches_and_moves_the_snapshot(
    tmp_path: Path, remote: tuple[RepoBuilder, Path]
) -> None:
    builder, bare = remote
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    new_sha = advance(builder, bare, "Hi {{ name }}\n")
    assert repos.get(repo_id).sha != new_sha  # the page moves only on refresh
    age(clone_dir(tmp_path), 61)
    assert repos.refresh(repo_id).sha == new_sha


def test_refresh_is_rate_limited_to_one_fetch_a_minute(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    builder, bare = remote
    _, first = built
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    advance(builder, bare, "Hi {{ name }}\n")
    age(clone_dir(tmp_path), 50)
    assert repos.refresh(repo_id).sha == first  # fetched 50 s ago: no fetch


def test_refresh_follows_the_remote_default_branch(
    tmp_path: Path, remote: tuple[RepoBuilder, Path]
) -> None:
    builder, bare = remote
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    builder.branch("trunk")
    trunk = advance(builder, bare, "trunk\n", branch="trunk")
    subprocess.run(["git", "-C", str(bare), "symbolic-ref", "HEAD", "refs/heads/trunk"], check=True)
    age(clone_dir(tmp_path), 61)
    detail = repos.refresh(repo_id)
    assert (detail.sha, detail.branch) == (trunk, "trunk")


def test_configured_ref(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    builder, bare = remote
    builder.branch("dev")
    dev = advance(builder, bare, "dev\n", branch="dev")
    detail = Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag", "dev")
    assert (detail.sha, detail.branch, detail.ref) == (dev, "dev", "dev")


def test_configured_tag(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    """A tag works as a ref too (a remote branch of the same name wins); it names no branch."""
    builder, bare = remote
    released = advance(builder, bare, "v1\n")
    builder.tag("v1.0")
    builder.git("push", "-q", str(bare), "v1.0")
    advance(builder, bare, "after v1\n")
    detail = Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag", "v1.0")
    assert (detail.sha, detail.branch, detail.ref) == (released, None, "v1.0")


def test_unknown_configured_ref(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    with pytest.raises(SourceError, match="nope"):
        Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag", "nope")


def test_reopen_reuses_the_clone_and_fetches_when_stale(
    tmp_path: Path, remote: tuple[RepoBuilder, Path]
) -> None:
    builder, bare = remote
    Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag")
    new_sha = advance(builder, bare, "Hi\n")
    exe, log = recording_git(tmp_path)
    fresh = Repos(git_executable=exe, github=settings_for(tmp_path)).open_github("owner/lite-rag")
    assert fresh.sha != new_sha  # cloned moments ago: not fetched again
    assert "fetch" not in log.read_text()
    age(clone_dir(tmp_path), 11 * 60)
    stale = Repos(git_executable=exe, github=settings_for(tmp_path)).open_github("owner/lite-rag")
    assert stale.sha == new_sha
    calls = log.read_text().splitlines()
    assert sum(" fetch " in f" {c} " for c in calls) == 1
    assert not any(" clone " in f" {c} " for c in calls)


def test_concurrent_opens_clone_once(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    # a slow clone, so the second open arrives while the first is still cloning
    exe, log = recording_git(tmp_path, before='case "$*" in *" clone "*) sleep 0.5;; esac')
    repos = Repos(git_executable=exe, github=settings_for(tmp_path))
    results: list[str] = []
    errors: list[BaseException] = []

    def open_it() -> None:
        try:
            results.append(repos.open_github("owner/lite-rag").sha)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=open_it) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert errors == []
    assert len(results) == 3 and len(set(results)) == 1
    calls = log.read_text().splitlines()
    assert sum(" clone " in f" {c} " for c in calls) == 1
    assert sum(" fetch " in f" {c} " for c in calls) == 0


def test_clone_failure_is_a_mapped_502_and_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(FetchFailed) as info:
        Repos(github=settings_for(tmp_path)).open_github("owner/missing")
    assert info.value.status == 502
    assert info.value.public() == "repository not found or no access"
    parent = clone_dir(tmp_path, repo="missing").parent
    assert sorted(p.name for p in parent.iterdir()) == [".missing.lock"]


def test_fetch_failure_on_open_keeps_the_cached_clone(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    _, sha = built
    _, bare = remote
    Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag")
    bare.rename(bare.with_name("gone.git"))
    age(clone_dir(tmp_path), 11 * 60)
    assert Repos(github=settings_for(tmp_path)).open_github("owner/lite-rag").sha == sha


def test_refresh_failure_is_a_mapped_502(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    _, bare = remote
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    bare.rename(bare.with_name("gone.git"))
    age(clone_dir(tmp_path), 61)
    with pytest.raises(FetchFailed, match="repository not found or no access"):
        repos.refresh(repo_id)


def test_secret_in_git_output_reaches_neither_the_error_nor_the_log(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A credential helper's secret echoed by git (in a URL, a key=value, or bare) is masked."""
    stderr = (
        f"fatal: Authentication failed for 'https://x-access-token:{SECRET}@github.com/o/r.git/'"
        f"\\npassword={SECRET}\\nraw {SECRET}"
    )
    exe = fake_git(tmp_path, "authgit", f'printf "{stderr}\\n" >&2; exit 128')
    repos = Repos(git_executable=exe, github=settings_for(tmp_path, token=SECRET))
    with caplog.at_level(logging.DEBUG), pytest.raises(FetchFailed) as info:
        repos.open_github("owner/private")
    assert info.value.public() == "authentication failed"
    assert "Authentication failed" in caplog.text  # git's output is logged ...
    assert SECRET not in caplog.text  # ... redacted
    assert SECRET not in str(info.value)


def test_token_is_never_in_argv_url_or_config(
    tmp_path: Path, remote: tuple[RepoBuilder, Path]
) -> None:
    exe, log = recording_git(tmp_path)
    repos = Repos(git_executable=exe, github=settings_for(tmp_path, token=SECRET))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    age(clone_dir(tmp_path), 61)
    repos.refresh(repo_id)
    argv = log.read_text()
    assert " clone " in argv and " fetch " in argv
    assert SECRET not in argv
    config = (clone_dir(tmp_path) / ".git" / "config").read_text()
    assert SECRET not in config
    assert "credential" not in config
    assert f"url = file://{tmp_path / 'remotes'}/owner/lite-rag.git" in config


def test_collision_is_refused_before_cloning(
    tmp_path: Path, built: tuple[RepoBuilder, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    builder, _ = built
    monkeypatch.setattr(sources, "repo_id_for", lambda _source: "f" * 16)
    repos = Repos(github=settings_for(tmp_path))
    repos.open_local(builder.root)
    with pytest.raises(SourceError, match="collision"):
        repos.open_github("owner/lite-rag")
    assert not (tmp_path / "cache").exists()


def test_open_source_dispatch(
    tmp_path: Path, remote: tuple[RepoBuilder, Path], built: tuple[RepoBuilder, str]
) -> None:
    builder, _ = built
    repos = Repos(github=settings_for(tmp_path))
    assert repos.open_source(str(builder.root)).kind == "local"
    assert repos.open_source("Owner/Lite-Rag").kind == "github"
    assert repos.open_source("https://github.com/owner/lite-rag.git").kind == "github"
    with pytest.raises(SourceError, match="does not exist"):
        repos.open_source(str(tmp_path / "missing"))
    assert [r.kind for r in repos.list()] == ["local", "github"]


def test_refresh_of_a_local_repo_re_resolves(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    builder.write("prompts/a.j2", "Hi\n")
    second = builder.commit("second")
    assert repos.refresh(repo_id).sha == second
