"""Prompt histories at a snapshot (design §8): one main-line pass for every prompt's versions,
marks computed per tag, content reads, and the working copy. Everything derived from git is cached
per snapshot (LRU); the working copy is asked on each request, since it changes under us.

A request's `path` / `rev` are checked against the snapshot's own index before git sees anything
derived from them (design §13.4): git only ever receives shas and paths that came from git.
"""

import os
import re
import stat
import threading
from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

from lite_prompt import template
from lite_prompt.contracts import (
    Content,
    Diff,
    Mark,
    PromptList,
    PromptSummary,
    Side,
    TokenDelta,
    Version,
    VersionList,
)
from lite_prompt.diff import diff_texts
from lite_prompt.discovery import Discovered, discover
from lite_prompt.errors import NotFound, NotText, TooLarge
from lite_prompt.git import Git, LogCommit, TagRef, WorktreeState
from lite_prompt.sources import Snapshot
from lite_prompt.tokens import Counter

WORKTREE = "WORKTREE"
MAX_READ = 1024 * 1024  # a version over 1 MB is not shown (design §7)
TEXT_PROBE = 8 * 1024  # a NUL in the first 8 KB means not text
CACHE_SNAPSHOTS = 8


@dataclass(frozen=True)
class VersionRecord:
    sha: str
    pos: int  # position on the main line, 0 = the snapshot itself (newest)
    path: str  # the prompt's path at this version
    blob: str
    author: str
    date: str
    subject: str
    is_merge: bool


@dataclass
class PromptHistory:
    path: str
    versions: list[VersionRecord]  # newest first
    history_start: Literal["root", "added"] = "root"
    marks: dict[str, list[Mark]] = field(default_factory=dict)  # by version sha, newest tag first
    latest_mark: str | None = None


def build_index(commits: list[LogCommit], paths: Iterable[str]) -> dict[str, PromptHistory]:
    """Every prompt's versions from one main-line pass (design §8.1), walking newest → oldest and
    tracking each prompt's path backwards: M with a new blob → a version; R → a version when the
    blob changed, and the older commits know the prompt by its old path; A → the first version,
    the history ends there; T and mode-only changes → no version. A history that ends at an
    addition while older commits touched that path (delete + re-add) starts at "added"."""
    histories = {p: PromptHistory(p, []) for p in paths}
    tracking = {p: p for p in paths}  # path in the commit being walked → prompt
    ended: dict[str, str] = {}  # path whose prompt's history ended at an addition → prompt
    for pos, commit in enumerate(commits):
        if not tracking and not ended:
            break
        for change in commit.changes:
            for p in (change.old_path, change.new_path):
                if p in ended:
                    histories[ended.pop(p)].history_start = "added"
        gone: list[str] = []
        moves: dict[str, str] = {}
        added: dict[str, str] = {}
        for change in commit.changes:
            key = tracking.get(change.new_path)
            if key is None or change.status not in ("A", "M", "R"):
                continue
            if change.status == "A" or change.old_blob != change.new_blob:
                histories[key].versions.append(
                    VersionRecord(
                        commit.sha,
                        pos,
                        change.new_path,
                        change.new_blob,
                        commit.author,
                        commit.date,
                        commit.subject,
                        commit.is_merge,
                    )
                )
            if change.status == "A":
                gone.append(change.new_path)
                added[change.new_path] = key
            elif change.status == "R":
                gone.append(change.new_path)
                moves[change.old_path] = key
        for p in gone:
            del tracking[p]
        tracking.update(moves)
        for change in commit.changes:  # the same commit moved older content away from that path
            if change.status == "R" and change.old_path in added:
                histories[added.pop(change.old_path)].history_start = "added"
        ended.update(added)
    return histories


def _natural(name: str) -> list[tuple[int, int | str]]:
    """Sort key so that v1.10 follows v1.9."""
    return [(0, int(part)) if part.isdigit() else (1, part) for part in re.split(r"(\d+)", name)]


def _anchors(git: Git, tags: list[TagRef], positions: dict[str, int]) -> dict[str, int | None]:
    """For each tag commit, the main-line position of its newest main-line ancestor (design §8.3
    step 1). A main-line tag is a lookup; for the others one `rev-list --parents` gives their
    ancestry and a memoised walk stops at the first main-line commit on each path."""
    anchors: dict[str, int | None] = {}
    off = sorted({t.commit for t in tags if t.commit not in positions})
    graph = git.parents(off) if off else {}
    for tag in tags:
        if tag.commit in positions:
            anchors[tag.commit] = positions[tag.commit]
    for start in off:
        stack = [start]
        while stack:
            commit = stack[-1]
            if commit in anchors:
                stack.pop()
                continue
            if commit in positions:
                anchors[commit] = positions[commit]
                stack.pop()
                continue
            parents = graph.get(commit, ())
            pending = [p for p in parents if p not in anchors]
            if pending:
                stack.extend(pending)
                continue
            known = [a for p in parents if (a := anchors[p]) is not None]
            anchors[commit] = min(known) if known else None
            stack.pop()
    return anchors


def apply_marks(
    git: Git, sha: str, commits: list[LogCommit], histories: dict[str, PromptHistory], pattern: str
) -> None:
    """Marks per tag, not per prompt (design §8.3): anchor each reachable tag matching `pattern`
    on the main line, put it on each prompt's newest version at or before the anchor, and for a
    tag off the main line say whether the prompt at the tag differs from that version."""
    if not histories:
        return
    tags = [t for t in git.tags_reachable(sha) if fnmatchcase(t.name, pattern)]
    if not tags:
        return
    positions = {c.sha: pos for pos, c in enumerate(commits)}
    anchors = _anchors(git, tags, positions)
    placed: list[tuple[PromptHistory, VersionRecord, TagRef, int]] = []
    for history in histories.values():
        version_positions = [v.pos for v in history.versions]
        for tag in tags:
            anchor = anchors.get(tag.commit)
            if anchor is None:
                continue
            i = bisect_left(version_positions, anchor)
            if i < len(history.versions):
                placed.append((history, history.versions[i], tag, anchor))
    checks = [
        (tag.commit, version.path)
        for _, version, tag, _ in placed
        if tag.commit not in positions and "\n" not in version.path
    ]
    at_tag = dict(zip(checks, git.objects_at(checks), strict=True))
    ordered: dict[tuple[str, str], list[tuple[int, str, bool]]] = {}
    for history, version, tag, anchor in placed:
        blob = at_tag.get((tag.commit, version.path), version.blob)
        ordered.setdefault((history.path, version.sha), []).append(
            (anchor, tag.name, blob != version.blob)
        )
    for (path, version_sha), marks in ordered.items():
        marks.sort(key=lambda m: _natural(m[1]), reverse=True)
        marks.sort(key=lambda m: m[0])  # stable: newest anchor first, then highest name
        histories[path].marks[version_sha] = [Mark(tag=n, differs=d) for _, n, d in marks]
    for history in histories.values():
        for version in history.versions:
            if version.sha in history.marks:
                history.latest_mark = history.marks[version.sha][0].tag
                break


@dataclass
class _Indexed:
    discovered: Discovered
    histories: dict[str, PromptHistory]  # by path at the snapshot
    by_rev: dict[tuple[str, str], VersionRecord]  # (path at that version, sha)


def _index(snapshot: Snapshot) -> _Indexed:
    discovered = discover(snapshot.git, snapshot.sha, snapshot.rules)
    paths = [p.path for p in discovered.prompts]
    commits = snapshot.git.main_line(snapshot.sha) if paths else []
    histories = build_index(commits, paths)
    apply_marks(snapshot.git, snapshot.sha, commits, histories, discovered.config.tag_pattern)
    by_rev = {(v.path, v.sha): v for h in histories.values() for v in h.versions}
    return _Indexed(discovered, histories, by_rev)


def _safe_relative(path: str) -> bool:
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _read_worktree(root: Path, path: str) -> bytes | None:
    """A prompt's bytes on disk: a regular file reached without following any symlink. Each
    component is opened relative to its parent with O_NOFOLLOW, so a directory swapped for a
    symlink mid-read is refused, not followed (no check-then-open gap)."""
    *dirs, name = path.split("/")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in dirs:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        file_fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError as exc:
        raise NotFound(f"{path} is deleted in the working copy") from exc
    except OSError as exc:  # ELOOP / ENOTDIR: a symlink on the way, or a file for a directory
        raise NotText(f"{path} is not a regular file in the working copy") from exc
    finally:
        os.close(fd)
    with os.fdopen(file_fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise NotText(f"{path} is not a regular file in the working copy")
        data = handle.read(MAX_READ + 1)
    return None if len(data) > MAX_READ else data  # the same contract as Git.read_blob


def _text(raw: bytes, what: str) -> str:
    if b"\x00" in raw[:TEXT_PROBE]:
        raise NotText(f"{what} is not text (a NUL byte in its first 8 KB)")
    return raw.decode("utf-8", "replace")


class History:
    """History reads for every open repo, cached per snapshot."""

    def __init__(self, counter: Counter, *, cache_size: int = CACHE_SNAPSHOTS) -> None:
        """`counter`: the token estimate for content and diffs (design §11)."""
        self._counter = counter
        self._cache: OrderedDict[tuple[Path, str, str], _Indexed] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()  # guards the cache and the per-key build locks only
        self._building: dict[tuple[Path, str, str], threading.Lock] = {}

    def _indexed(self, snapshot: Snapshot) -> _Indexed:
        """The index of a snapshot (and its tag state), built once: a second request for the same
        key waits for that build; requests for other repos or snapshots never wait on it."""
        key = (snapshot.root, snapshot.sha, snapshot.git.tags_fingerprint())
        with self._lock:
            hit = self._cache.get(key)
            if hit is not None:
                self._cache.move_to_end(key)
                return hit
            building = self._building.setdefault(key, threading.Lock())
        with building:
            with self._lock:
                hit = self._cache.get(key)
            if hit is not None:
                return hit
            built = _index(snapshot)
            with self._lock:
                self._cache[key] = built
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
                self._building.pop(key, None)
            return built

    @staticmethod
    def _worktree(snapshot: Snapshot, paths: list[str]) -> dict[str, WorktreeState]:
        """Working-copy changes, only when the snapshot is the checked-out HEAD (design §8.4)."""
        safe = [p for p in paths if _safe_relative(p)]
        if not snapshot.worktree or not safe:
            return {}
        if snapshot.git.resolve_commit("HEAD") != snapshot.sha:
            return {}
        return snapshot.git.worktree_changes(safe)

    def _history(self, snapshot: Snapshot, path: str) -> PromptHistory:
        history = self._indexed(snapshot).histories.get(path)
        if history is None:
            raise NotFound(f"{path!r} is not a prompt at this snapshot")
        return history

    def _version(self, snapshot: Snapshot, path: str, rev: str) -> VersionRecord:
        """The allow-list for a commit rev (design §13.4): `path` is a prompt's path at that
        version (as `versions` lists it) or the prompt's path at the snapshot, and `rev` is one of
        that prompt's versions."""
        indexed = self._indexed(snapshot)
        version = indexed.by_rev.get((path, rev))
        if version is None and path in indexed.histories:
            version = next((v for v in indexed.histories[path].versions if v.sha == rev), None)
        if version is None:
            raise NotFound(f"{rev!r} is not a version of {path!r} at this snapshot")
        return version

    def prompts(self, snapshot: Snapshot) -> PromptList:
        indexed = self._indexed(snapshot)
        changed = self._worktree(snapshot, list(indexed.histories))
        return PromptList(
            at=snapshot.sha,
            prompts=[
                PromptSummary(
                    path=h.path,
                    id=h.path,
                    versions=len(h.versions),
                    last_change=h.versions[0].date if h.versions else "",
                    latest_mark=h.latest_mark,
                    modified=h.path in changed,
                )
                for h in indexed.histories.values()
            ],
            config_source=indexed.discovered.config_source,
            config_error=indexed.discovered.config_error,
        )

    def versions(self, snapshot: Snapshot, path: str) -> VersionList:
        history = self._history(snapshot, path)
        rows: list[Version] = []
        state = self._worktree(snapshot, [path]).get(path)
        if state is not None:
            modified = state == "modified"
            rows.append(
                Version(
                    rev=WORKTREE,
                    kind="worktree" if modified else "deleted",
                    number=None,
                    author=None,
                    date=None,
                    subject=None,
                    is_merge=False,
                    blob=None,
                    path=path,
                    marks=[],
                    tokens=None,  # the list reads no blobs (design §7); content carries it
                )
            )
        count = len(history.versions)
        rows.extend(
            Version(
                rev=v.sha,
                kind="commit",
                number=count - i,
                author=v.author,
                date=v.date,
                subject=v.subject,
                is_merge=v.is_merge,
                blob=v.blob,
                path=v.path,
                marks=history.marks.get(v.sha, []),
                tokens=None,
            )
            for i, v in enumerate(history.versions)
        )
        return VersionList(
            at=snapshot.sha,
            path=path,
            id=path,
            versions=rows,
            history_start=history.history_start,
        )

    def content(self, snapshot: Snapshot, path: str, rev: str) -> Content:
        if rev == WORKTREE:
            self._history(snapshot, path)
            if self._worktree(snapshot, [path]).get(path) != "modified":
                raise NotFound(f"{path!r} has no working-copy change to show")
            raw, blob = _read_worktree(snapshot.root, path), None
        else:
            version = self._version(snapshot, path, rev)
            path = version.path  # where the text lives at that version
            raw, blob = snapshot.git.read_blob(version.blob, MAX_READ), version.blob
        if raw is None:
            raise TooLarge(f"{path} at {rev[:12]} is over {MAX_READ // (1024 * 1024)} MB")
        text = _text(raw, f"{path} at {rev[:12]}")
        return Content(
            at=snapshot.sha,
            path=path,
            rev=rev,
            text=text,
            blob=blob,
            tokens=self._counter.count(text),
            variables=template.analyze(text) if template.is_template(path, text) else None,
        )

    def diff(self, snapshot: Snapshot, left: Side, right: Side, *, context: int = 3) -> Diff:
        """Two readable versions, each checked like `content` (allow-list first), compared
        (design §9-§11)."""
        a = self.content(snapshot, left.path, left.rev)
        b = self.content(snapshot, right.path, right.rev)
        text = diff_texts(a.text, b.text, context=context)
        return Diff(
            at=snapshot.sha,
            left=left,
            right=right,
            summary=text.summary,
            newline_style_changed=text.newline_style_changed,
            coarse=text.coarse,
            inline_skipped=text.inline_skipped,
            hunks=text.hunks,
            variables=template.compare(a.variables, b.variables),
            tokens=TokenDelta(left=a.tokens, right=b.tokens),
        )
