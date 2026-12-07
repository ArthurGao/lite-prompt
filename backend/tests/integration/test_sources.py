from pathlib import Path

import pytest

from lite_prompt import sources
from lite_prompt.errors import NotFound, SourceError
from lite_prompt.sources import Repos, repo_id_for
from tests.repo_builder import RepoBuilder


def test_open_local_resolves_toplevel(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    detail = Repos().open_local(builder.root / "prompts")
    assert detail.source == str(builder.root.resolve())
    assert detail.name == "lite-rag"
    assert detail.sha == sha
    assert detail.branch == "main"
    assert detail.kind == "local"
    assert detail.ref == "HEAD"


def test_repo_id_is_stable(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos()
    first = repos.open_local(builder.root)
    second = repos.open_local(builder.root / "prompts")
    assert first.repo_id == second.repo_id == repo_id_for(str(builder.root.resolve()))
    assert len(first.repo_id) == 16
    assert [r.repo_id for r in repos.list()] == [first.repo_id]


def test_sha_reresolved(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    builder.write("prompts/a.j2", "Hi {{ name }}\n")
    new_sha = builder.commit("second")
    assert repos.get(repo_id).sha == new_sha


def test_non_git_dir(tmp_path: Path) -> None:
    (tmp_path / "plain").mkdir()
    with pytest.raises(SourceError, match=r"cannot open .*plain as a git repository: fatal: "):
        Repos().open_local(tmp_path / "plain")


def test_missing_dir(tmp_path: Path) -> None:
    with pytest.raises(SourceError, match="does not exist"):
        Repos().open_local(tmp_path / "missing")


def test_bad_ref(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    with pytest.raises(SourceError, match="nope"):
        Repos().open_local(builder.root, ref="nope")


def test_empty_repo(tmp_path: Path) -> None:
    RepoBuilder(tmp_path / "empty")
    with pytest.raises(SourceError, match="has no commits"):
        Repos().open_local(tmp_path / "empty")


def test_detached_head(built: tuple[RepoBuilder, str]) -> None:
    builder, first_sha = built
    builder.write("prompts/a.j2", "changed\n")
    builder.commit("second")
    builder.checkout_detached(first_sha)
    detail = Repos().open_local(builder.root)
    assert detail.branch is None
    assert detail.sha == first_sha


def test_unicode_path(tmp_path: Path) -> None:
    builder = RepoBuilder(tmp_path / "提示 词")
    builder.write("prompts/问候.txt", "你好\n")
    sha = builder.commit("first")
    detail = Repos().open_local(builder.root)
    assert detail.name == "提示 词"
    assert detail.sha == sha


def test_unknown_id() -> None:
    with pytest.raises(NotFound):
        Repos().get("0000000000000000")


def test_id_collision_refused(
    tmp_path: Path, built: tuple[RepoBuilder, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    builder, _ = built
    other = RepoBuilder(tmp_path / "other")
    other.write("prompts/b.txt", "x\n")
    other.commit("first")
    monkeypatch.setattr(sources, "repo_id_for", lambda _source: "f" * 16)
    repos = Repos()
    repos.open_local(builder.root)
    with pytest.raises(SourceError, match="collision"):
        repos.open_local(other.root)
    assert len(repos.list()) == 1


def test_snapshots_are_the_shas_this_process_resolved(built: tuple[RepoBuilder, str]) -> None:
    builder, first = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    builder.write("prompts/a.j2", "Hi {{ name }}\n")
    second = builder.commit("second")
    with pytest.raises(NotFound):  # committed, but not resolved by this process yet
        repos.snapshot(repo_id, second)
    assert repos.get(repo_id).sha == second
    old, new = repos.snapshot(repo_id, first), repos.snapshot(repo_id, second)
    assert (old.sha, new.sha) == (first, second)
    assert old.root == builder.root.resolve()
    assert old.worktree  # a local source has a working copy
    for bad in ("HEAD", "main", first[:12], first.upper(), "--all"):
        with pytest.raises(NotFound):
            repos.snapshot(repo_id, bad)
    with pytest.raises(NotFound):
        repos.snapshot("0000000000000000", first)


def test_snapshots_are_bounded(
    built: tuple[RepoBuilder, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    builder, first = built
    monkeypatch.setattr(sources, "MAX_SNAPSHOTS", 2)
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    later = []
    for i in range(2):
        builder.write("prompts/a.j2", f"v{i}\n")
        later.append(builder.commit(f"c{i}"))
        repos.get(repo_id)
    with pytest.raises(NotFound):  # the oldest of three fell out
        repos.snapshot(repo_id, first)
    assert [repos.snapshot(repo_id, s).sha for s in later] == later
