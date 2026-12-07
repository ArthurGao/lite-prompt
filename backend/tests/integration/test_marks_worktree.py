"""P2 acceptance (design §15): release marks (§8.3) and the working copy (§8.4)."""

import time
from pathlib import Path

import pytest

from lite_prompt.errors import NotText
from lite_prompt.history import History, _read_worktree
from lite_prompt.sources import Repos
from lite_prompt.tokens import FakeCounter
from tests.api import Api, open_api
from tests.repo_builder import RepoBuilder
from tests.synthetic import build_synthetic


def marks_by_rev(versions: list[dict[str, object]]) -> dict[object, object]:
    return {v["rev"]: v["marks"] for v in versions if v["marks"]}


def test_marks_on_the_main_line(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("other.txt", "before the prompt\n")
    b.commit("no prompt yet")
    b.tag("v0.1")  # before the prompt existed: no mark on it
    b.write("prompts/a.md", "one\n")
    v1 = b.commit("one")
    b.tag("v1.0", message="annotated release")
    b.write("other.txt", "unrelated\n")
    b.commit("unrelated")  # a tag here marks v1 still: it contains v1
    b.tag("v1.1")
    b.tag("nightly")  # does not match tag_pattern "v*"
    b.write("prompts/a.md", "two\n")
    v2 = b.commit("two")
    b.tag("v1.10")
    b.tag("v1.9")
    api = open_api(b.root)
    at = api.sha()
    versions = api.get("versions", at=at, path="prompts/a.md")["versions"]
    assert marks_by_rev(versions) == {
        v2: [{"tag": "v1.10", "differs": False}, {"tag": "v1.9", "differs": False}],
        v1: [{"tag": "v1.1", "differs": False}, {"tag": "v1.0", "differs": False}],
    }
    [prompt] = api.get("prompts", at=at)["prompts"]
    assert prompt["latest_mark"] == "v1.10"


def test_tag_cut_on_a_branch(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "one\n")
    b.write("prompts/b.md", "bee\n")
    v1 = b.commit("one")
    b.branch("release")
    b.write("prompts/a.md", "one, patched on the release branch\n")
    b.commit("patch a on the branch")
    b.tag("v1.0.1", message="patch release")  # off the main line, changed a.md, not b.md
    b.switch("main")
    b.write("prompts/a.md", "two\n")
    v2 = b.commit("two")
    b.merge("release", message="merge release", strategy="ours")  # reachable, off the main line
    b.branch("unmerged")
    b.write("prompts/a.md", "never merged\n")
    b.commit("unmerged")
    b.tag("v9.9")  # not reachable from the snapshot: ignored
    b.switch("main")
    api = open_api(b.root)
    at = api.sha()
    a = api.get("versions", at=at, path="prompts/a.md")["versions"]
    assert marks_by_rev(a) == {v1: [{"tag": "v1.0.1", "differs": True}]}
    assert v2 not in marks_by_rev(a)
    bee = api.get("versions", at=at, path="prompts/b.md")["versions"]
    assert marks_by_rev(bee) == {v1: [{"tag": "v1.0.1", "differs": False}]}


def test_tag_on_a_branch_that_merged_the_main_line_back(tmp_path: Path) -> None:
    """The anchor is the newest main-line ancestor: a branch that merged main in after a later
    version anchors at that version, not at its branch point."""
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "one\n")
    v1 = b.commit("one")
    b.branch("release")
    b.write("notes.txt", "release notes\n")
    b.commit("release work")
    b.switch("main")
    b.write("prompts/a.md", "two\n")
    v2 = b.commit("two")
    b.switch("release")
    b.merge("main", message="sync main into release")
    b.tag("v2.0-rc")  # parents: release work (anchor v1) and v2 (anchor v2)
    b.switch("main")
    b.write("prompts/a.md", "three\n")
    b.commit("three")
    b.merge("release", message="merge release")
    api = open_api(b.root)
    versions = api.get("versions", at=api.sha(), path="prompts/a.md")["versions"]
    assert marks_by_rev(versions) == {v2: [{"tag": "v2.0-rc", "differs": False}]}
    assert v1 not in marks_by_rev(versions)


def test_marks_on_one_version_newest_release_first(tmp_path: Path) -> None:
    """Order is by the release's place on the main line, not by name: a later release with a
    lower-sorting name still comes first, and is the prompt's latest mark."""
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "one\n")
    v1 = b.commit("one")
    b.tag("v2.0")
    b.commit("later", allow_empty=True)
    b.tag("v1.5-backport")
    api = open_api(b.root)
    at = api.sha()
    versions = api.get("versions", at=at, path="prompts/a.md")["versions"]
    assert marks_by_rev(versions) == {
        v1: [{"tag": "v1.5-backport", "differs": False}, {"tag": "v2.0", "differs": False}]
    }
    assert api.get("prompts", at=at)["prompts"][0]["latest_mark"] == "v1.5-backport"


def test_mark_follows_a_rename(tmp_path: Path) -> None:
    body = "".join(f"line {i}\n" for i in range(10))
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/old.md", body)
    v1 = b.commit("one")
    b.branch("rc")
    b.commit("rc marker", allow_empty=True)
    b.tag("v1.0-rc")  # off the main line, prompt unchanged at its old path
    b.switch("main")
    b.merge("rc", message="merge rc")
    b.rename("prompts/old.md", "prompts/new.md")
    b.commit("rename")
    api = open_api(b.root)
    versions = api.get("versions", at=api.sha(), path="prompts/new.md")["versions"]
    assert marks_by_rev(versions) == {v1: [{"tag": "v1.0-rc", "differs": False}]}


@pytest.mark.timing
def test_marks_timing_on_a_large_repo(tmp_path: Path) -> None:
    """Design §15 P2: 5 000 main-line commits, 300 tags (50 off the main line), 60 prompts → all
    marks in under 3 s (the whole prompt list, history pass included, is timed)."""
    syn = build_synthetic(tmp_path / "big")
    repos = Repos()
    detail = repos.open_local(syn.root)
    snapshot = repos.snapshot(detail.repo_id, detail.sha)
    history = History(FakeCounter())
    started = time.monotonic()
    listed = history.prompts(snapshot)
    elapsed = time.monotonic() - started
    assert elapsed < 3.0, f"marks took {elapsed:.2f} s"
    assert len(listed.prompts) == 60
    marks = [
        (m.tag, m.differs)
        for p in listed.prompts
        for v in history.versions(snapshot, p.path).versions
        for m in v.marks
    ]
    on_main = {t for t, differs in marks if t in syn.tags_on_main and not differs}
    assert on_main == set(syn.tags_on_main)  # every main-line tag marks every prompt
    assert len(marks) == 300 * 60  # every tag postdates every prompt's first version
    # each off-line tag's branch edited exactly one prompt: one "differs" per tag
    differing = sorted(t for t, differs in marks if differs)
    assert differing == sorted(syn.tags_off_main)


# --- working copy (§8.4)


def wt_repo(tmp_path: Path) -> RepoBuilder:
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "a\n")
    b.write("prompts/b.md", "b\n")
    b.write("prompts/c.md", "c\n")
    b.commit("one")
    return b


def test_modified_and_deleted_in_the_working_copy(tmp_path: Path) -> None:
    b = wt_repo(tmp_path)
    b.write("prompts/a.md", "a, edited on disk\n")
    (b.root / "prompts/b.md").unlink()
    api = open_api(b.root)
    at = api.sha()
    listed = api.get("prompts", at=at)["prompts"]
    assert [(p["path"], p["modified"]) for p in listed] == [
        ("prompts/a.md", True),
        ("prompts/b.md", True),
        ("prompts/c.md", False),
    ]
    a = api.get("versions", at=at, path="prompts/a.md")["versions"]
    assert [(v["rev"], v["kind"], v["number"]) for v in a] == [
        ("WORKTREE", "worktree", None),
        (at, "commit", 1),
    ]
    bee = api.get("versions", at=at, path="prompts/b.md")["versions"]
    assert [(v["rev"], v["kind"], v["blob"], v["tokens"]) for v in bee] == [
        ("WORKTREE", "deleted", None, None),
        (at, "commit", bee[1]["blob"], None),
    ]
    assert [v["rev"] for v in api.get("versions", at=at, path="prompts/c.md")["versions"]] == [at]
    content = api.get("content", at=at, path="prompts/a.md", rev="WORKTREE")
    assert content["text"] == "a, edited on disk\n"
    assert content["rev"] == "WORKTREE"
    assert api.status("content", at=at, path="prompts/b.md", rev="WORKTREE") == (404, "not_found")
    assert api.status("content", at=at, path="prompts/c.md", rev="WORKTREE") == (404, "not_found")


def test_staged_change_counts_as_modified(tmp_path: Path) -> None:
    b = wt_repo(tmp_path)
    b.write("prompts/c.md", "staged\n")
    b.git("add", "prompts/c.md")
    api = open_api(b.root)
    listed = api.get("prompts", at=api.sha())["prompts"]
    assert [p["path"] for p in listed if p["modified"]] == ["prompts/c.md"]


def test_autocrlf_clean_status_is_not_modified(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.git("config", "core.autocrlf", "true")
    (b.root / "prompts").mkdir()
    (b.root / "prompts/a.md").write_bytes(b"line one\r\nline two\r\n")
    b.commit("crlf on disk, LF in the repo")
    assert b.git("show", "HEAD:prompts/a.md") == "line one\nline two\n"
    time.sleep(0.01)
    (b.root / "prompts/a.md").write_bytes(b"line one\r\nline two\r\n")  # stat-dirty, same text
    assert b.git("status", "--porcelain") == ""
    api = open_api(b.root)
    listed = api.get("prompts", at=api.sha())["prompts"]
    assert [(p["path"], p["modified"]) for p in listed] == [("prompts/a.md", False)]


def test_no_working_copy_when_the_ref_is_not_head(tmp_path: Path) -> None:
    b = wt_repo(tmp_path)
    first = b.git("rev-parse", "HEAD").strip()
    b.write("prompts/a.md", "a2\n")
    b.commit("two")
    b.write("prompts/a.md", "a3, uncommitted\n")
    api = open_api(b.root, ref=first)  # an older commit: the working copy is not its child
    at = api.sha()
    assert at == first
    listed = api.get("prompts", at=at)["prompts"]
    assert not any(p["modified"] for p in listed)
    assert [v["rev"] for v in api.get("versions", at=at, path="prompts/a.md")["versions"]] == [
        first
    ]
    assert api.status("content", at=at, path="prompts/a.md", rev="WORKTREE") == (404, "not_found")


def test_old_snapshot_has_no_working_copy(tmp_path: Path) -> None:
    b = wt_repo(tmp_path)
    api = open_api(b.root)
    old = api.sha()
    b.write("prompts/a.md", "a2\n")
    b.commit("two")
    b.write("prompts/a.md", "a3, uncommitted\n")
    new = api.sha()
    revs = [v["rev"] for v in api.get("versions", at=new, path="prompts/a.md")["versions"]]
    assert revs == ["WORKTREE", new, old]
    revs = [v["rev"] for v in api.get("versions", at=old, path="prompts/a.md")["versions"]]
    assert revs == [old]


def test_working_copy_symlink_is_not_followed(tmp_path: Path) -> None:
    b = wt_repo(tmp_path)
    secret = tmp_path / "secret.txt"
    secret.write_text("outside the repo\n")
    (b.root / "prompts/a.md").unlink()
    (b.root / "prompts/a.md").symlink_to(secret)
    api = open_api(b.root)
    at = api.sha()
    code, error = api.status("content", at=at, path="prompts/a.md", rev="WORKTREE")
    assert (code, error) == (422, "not_text")


def test_working_copy_read_never_follows_a_swapped_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory swapped for a symlink after any up-front check (simulated: every lstat-based
    check says "no symlink") is still not followed: each component is opened with O_NOFOLLOW."""
    b = wt_repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.md").write_text("outside the repo\n")
    for name in ("a.md", "b.md", "c.md"):
        (b.root / "prompts" / name).unlink()
    (b.root / "prompts").rmdir()
    (b.root / "prompts").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(Path, "is_symlink", lambda self: False)
    with pytest.raises(NotText):
        _read_worktree(b.root, "prompts/a.md")


def test_a_new_tag_on_the_same_snapshot_shows_up(tmp_path: Path) -> None:
    """The index is cached per snapshot and tag state: a tag created (or fetched by refresh) while
    the branch sha stays the same reaches the marks on the next request."""
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "a\n")
    b.commit("first")
    api = open_api(b.root)
    at = api.sha()
    assert api.get("versions", at=at, path="prompts/a.md")["versions"][0]["marks"] == []
    b.tag("v9.0")
    marks = api.get("versions", at=at, path="prompts/a.md")["versions"][0]["marks"]
    assert marks == [{"tag": "v9.0", "differs": False}]


def test_one_repo_building_its_index_does_not_block_another(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from lite_prompt import history as history_module

    slow, fast = RepoBuilder(tmp_path / "slow"), RepoBuilder(tmp_path / "fast")
    for b in (slow, fast):
        b.write("prompts/a.md", "a\n")
        b.commit("first")
    release, started = threading.Event(), threading.Event()
    real_index = history_module._index

    def gated(snapshot, *args):  # type: ignore[no-untyped-def]
        if snapshot.root == slow.root.resolve():
            started.set()
            assert release.wait(10)
        return real_index(snapshot, *args)

    monkeypatch.setattr(history_module, "_index", gated)
    repos = Repos()
    slow_id, fast_id = repos.open_local(slow.root).repo_id, repos.open_local(fast.root).repo_id
    api_slow, api_fast = Api(repos, slow_id), Api(repos, fast_id)
    api_fast.client = api_slow.client  # one app, one History: the same cache and locks
    api_fast.base = f"/api/repos/{fast_id}"
    at_slow, at_fast = api_slow.sha(), api_fast.sha()
    waiting = threading.Thread(target=lambda: api_slow.get("prompts", at=at_slow))
    waiting.start()
    try:
        assert started.wait(10)
        begun = time.monotonic()
        listed = api_fast.get("prompts", at=at_fast)  # must not wait for the slow build
        assert time.monotonic() - begun < 2
        assert [p["path"] for p in listed["prompts"]] == ["prompts/a.md"]
    finally:
        release.set()
        waiting.join(10)
