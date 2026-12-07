"""Prompt histories at a snapshot (design §8): one main-line pass for every prompt's versions,
marks computed per tag, content reads, and the working copy. Everything derived from git is cached
per snapshot (LRU); the working copy is asked on each request, since it changes under us.

A request's `path` / `rev` are checked against the snapshot's own index before git sees anything
derived from them (design §13.4): git only ever receives shas and paths that came from git.

Prompts in code (design §18.4) ride on the same index: the source files the `[code]` rules select
are scanned at the snapshot, each candidate gets an id (`path#symbol[@n]`) and a verdict, and a
listed one's versions are its file's versions at which its text changed. Scans are cached by
(path, blob) for every snapshot and repo, so a blob is read and scanned once.

The model review (design §18.3): a snapshot's index, when it is built, prepares its uncertain
prompts in code for the reviewer. In local mode (the owner's own viewer) the build submits them;
in served mode only `request_reviews` does, called by the background pass (start-up and each timed
refresh), so no visitor's request ever starts a model call. Requests only look verdicts up when a
list is built, so a verdict that lands later shows without rebuilding the index.
"""

import hashlib
import json
import logging
import os
import re
import stat
import threading
from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

from lite_prompt import template
from lite_prompt.assist import MAX_DIFF, ChangeInput, ImproveInput, unified_text
from lite_prompt.code import Candidate, Scored
from lite_prompt.code.identity import (
    DefaultScanner,
    DetectedBy,
    Key,
    Keyed,
    Scanner,
    find,
    keyed,
    parse_id,
    prompt_id,
    verdict,
)
from lite_prompt.code.score import score
from lite_prompt.contracts import (
    CodeContext,
    Content,
    Diff,
    DraftAnalysis,
    DraftRef,
    DraftSide,
    Mark,
    PromptList,
    PromptSummary,
    Side,
    TokenCount,
    TokenDelta,
    Variables,
    Version,
    VersionList,
    normal_relative,
)
from lite_prompt.diff import diff_texts
from lite_prompt.discovery import Discovered, discover
from lite_prompt.drafts import make_patch
from lite_prompt.errors import BadDraft, NotAFile, NotFound, NotText, TooLarge
from lite_prompt.git import Git, LogCommit, TagRef, WorktreeState
from lite_prompt.review import Reviewer, ReviewItem, context_lines, review_item, source_lines
from lite_prompt.sources import Snapshot
from lite_prompt.tokens import Counter

log = logging.getLogger("lite_prompt.history")

WORKTREE = "WORKTREE"
MAX_READ = 1024 * 1024  # a version over 1 MB is not shown (design §7); nor is a larger source
# file scanned (§18.1)
TEXT_PROBE = 8 * 1024  # a NUL in the first 8 KB means not text
CACHE_SNAPSHOTS = 8
CACHE_SCAN_CHARS = 64 * 1024 * 1024  # candidate text kept in the scan cache, all files together
CONTEXT_LINES = 10  # code shown above and below a prompt found in code (design §18.5)
CONFIRMED = "config: confirmed in .lite-prompt.toml"
REVIEW_PENDING = "model: review pending"
ASSIST_CONTEXT = 3  # lines of context in the diff the assistant is shown


@dataclass(frozen=True)
class VersionRecord:
    sha: str
    pos: int  # position on the main line, 0 = the snapshot itself (newest)
    path: str  # the prompt's path at this version (a prompt in code: its file's)
    blob: str  # a prompt in code: its file's blob
    author: str
    date: str
    subject: str
    is_merge: bool
    key: Key | None = None  # a prompt in code: its key in the file at this version

    @property
    def prompt_id(self) -> str:
        """What names the prompt at this version: its path, or `path#symbol[@n]` in code."""
        return self.path if self.key is None else prompt_id(self.path, self.key)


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


TextDiffers = Callable[[list[tuple[VersionRecord, str | None]]], list[bool]]
"""For a prompt in code: whether its text in the file blob at a tag (None: no file there)
differs from its text at `version`, the blobs being different."""


def apply_marks(
    git: Git,
    sha: str,
    commits: list[LogCommit],
    histories: dict[str, PromptHistory],
    pattern: str,
    text_differs: TextDiffers | None = None,
) -> None:
    """Marks per tag, not per prompt (design §8.3): anchor each reachable tag matching `pattern`
    on the main line, put it on each prompt's newest version at or before the anchor, and for a
    tag off the main line say whether the prompt at the tag differs from that version (a prompt
    in code: its text, asked of `text_differs`, since the rest of its file may have changed)."""
    if not histories:
        return
    tags = [t for t in git.tags_reachable(sha) if fnmatchcase(t.name, pattern)]
    if not tags:
        return
    positions = {c.sha: pos for pos, c in enumerate(commits)}
    anchors = _anchors(git, tags, positions)
    placed: list[tuple[str, PromptHistory, VersionRecord, TagRef, int]] = []
    for name, history in histories.items():
        version_positions = [v.pos for v in history.versions]
        for tag in tags:
            anchor = anchors.get(tag.commit)
            if anchor is None:
                continue
            i = bisect_left(version_positions, anchor)
            if i < len(history.versions):
                placed.append((name, history, history.versions[i], tag, anchor))
    checks = list(
        dict.fromkeys(
            (tag.commit, version.path)
            for _, _, version, tag, _ in placed
            if tag.commit not in positions and "\n" not in version.path
        )
    )
    at_tag = dict(zip(checks, git.objects_at(checks), strict=True))
    blobs = [
        at_tag.get((tag.commit, version.path), version.blob) for _, _, version, tag, _ in placed
    ]
    differs = [
        blob != version.blob for (_, _, version, _, _), blob in zip(placed, blobs, strict=True)
    ]
    # a prompt in code whose file differs at the tag: compare its text, all in one batch
    texts = [
        i
        for i, (_, _, version, _, _) in enumerate(placed)
        if differs[i] and version.key is not None and text_differs is not None
    ]
    if texts and text_differs is not None:
        answers = text_differs([(placed[i][2], blobs[i]) for i in texts])
        for i, answer in zip(texts, answers, strict=True):
            differs[i] = answer
    ordered: dict[tuple[str, str], list[tuple[int, str, bool]]] = {}
    for (name, _, version, tag, anchor), differ in zip(placed, differs, strict=True):
        ordered.setdefault((name, version.sha), []).append((anchor, tag.name, differ))
    for (name, version_sha), marks in ordered.items():
        marks.sort(key=lambda m: _natural(m[1]), reverse=True)
        marks.sort(key=lambda m: m[0])  # stable: newest anchor first, then highest name
        histories[name].marks[version_sha] = [Mark(tag=n, differs=d) for _, n, d in marks]
    for history in histories.values():
        for version in history.versions:
            if version.sha in history.marks:
                history.latest_mark = history.marks[version.sha][0].tag
                break


@dataclass(frozen=True)
class CodePrompt:
    """A prompt found in code at the snapshot (design §18.4)."""

    file: str  # its file at the snapshot
    key: Key
    candidate: Candidate
    scored: Scored
    detected_by: DetectedBy


@dataclass
class _Indexed:
    discovered: Discovered
    histories: dict[str, PromptHistory]  # by id at the snapshot (a prompt file's id: its path)
    by_rev: dict[tuple[str, str], VersionRecord]  # (id at that version, sha)
    owners: dict[tuple[str, str], str]  # the same key -> the prompt's id at the snapshot
    code: dict[str, CodePrompt] = field(default_factory=dict)  # by id at the snapshot
    # the uncertain prompts in code as the model review sees them, by id; empty without a reviewer
    reviews: dict[str, ReviewItem] = field(default_factory=dict)


def _follow(candidates: Keyed, key: Key, newer: str | None) -> tuple[Key, Candidate] | None:
    """The candidate `key` names in an older version. When the newer version had the symbol's
    only string and this one has several, the one with the same text is it (the others were
    removed later); with none the same, `find`'s rule (the first one)."""
    symbol, n = key
    if n is None and newer is not None and (symbol, None) not in candidates:
        for k, c in candidates.items():
            if k[0] == symbol and c.text == newer:
                return k, c
    return find(candidates, key)


def code_history(
    file: PromptHistory, key: Key, scans: dict[tuple[str, str], Keyed]
) -> PromptHistory:
    """A prompt in code's versions (design §18.4): its file's versions, newest first, at which
    the candidate with `key` has a text different from the version before. The file's renames
    are followed; the history starts where the key is absent (added, or its symbol renamed)."""
    versions: list[VersionRecord] = []
    newer: str | None = None
    start = file.history_start
    for version in file.versions:
        hit = _follow(scans[(version.path, version.blob)], key, newer)
        if hit is None:
            start = "added"
            break
        key, candidate = hit
        record = replace(version, key=key)
        if versions and candidate.text == newer:
            versions[-1] = record  # the same text: it reached the main line earlier
        else:
            versions.append(record)
        newer = candidate.text
    return PromptHistory(file.path, versions, start)


def text_of(candidates: Keyed, key: Key) -> str | None:
    hit = find(candidates, key)
    return None if hit is None else hit[1].text


def _weight(result: Keyed) -> int:
    return 64 + sum(len(c.text) for c in result.values())


class Scans:
    """The scanner's results by (path, blob), for every snapshot and repo: a blob is read and
    scanned once (the path is in the key, since a candidate's symbol may come from it). A file
    over the read limit, or not text, has no candidates. Bounded by the candidate text it
    holds, least recently used first out."""

    def __init__(self, scanner: Scanner, chars: int = CACHE_SCAN_CHARS) -> None:
        self.scanner = scanner
        self._chars = chars
        self._held = 0
        self._cache: OrderedDict[tuple[str, str], Keyed] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, git: Git, pairs: Iterable[tuple[str, str]]) -> dict[tuple[str, str], Keyed]:
        """Each (path, blob)'s candidates; the blobs not scanned yet are read in one batch."""
        found: dict[tuple[str, str], Keyed] = {}
        missing: list[tuple[str, str]] = []
        with self._lock:
            for pair in dict.fromkeys(pairs):
                hit = self._cache.get(pair)
                if hit is None:
                    missing.append(pair)
                else:
                    self._cache.move_to_end(pair)
                    found[pair] = hit
        if missing:
            raw = git.read_blobs([blob for _, blob in missing], MAX_READ)
            fresh = {(path, blob): self._scan(path, raw[blob]) for path, blob in missing}
            self._store(fresh)
            found |= fresh
        return found

    def of_bytes(self, path: str, name: str, raw: bytes) -> Keyed:
        """The candidates of bytes already read, cached under (path, `name`): a blob sha, or a
        content hash for a working-copy file."""
        with self._lock:
            hit = self._cache.get((path, name))
            if hit is not None:
                self._cache.move_to_end((path, name))
        if hit is not None:
            return hit
        result = self._scan(path, raw)
        self._store({(path, name): result})
        return result

    def _store(self, results: dict[tuple[str, str], Keyed]) -> None:
        with self._lock:
            for pair, result in results.items():
                old = self._cache.pop(pair, None)
                if old is not None:
                    self._held -= _weight(old)
                self._cache[pair] = result
                self._held += _weight(result)
            while self._held > self._chars and len(self._cache) > 1:
                _, dropped = self._cache.popitem(last=False)
                self._held -= _weight(dropped)

    def _scan(self, path: str, raw: bytes | None) -> Keyed:
        if raw is None or not _is_text(raw):
            return {}
        try:
            return keyed(self.scanner.scan(path, raw))
        except Exception:  # one file the parser chokes on must not hide every other prompt
            log.exception("scanning %s failed; no prompts listed from it", path)
            return {}


def _index(snapshot: Snapshot, scans: Scans) -> _Indexed:
    """Prompt files and prompts in code at a snapshot, with their histories and marks. Reads
    each source file the `[code]` rules select once (unless `scans` has it), and the older
    versions of only the files that hold a listed prompt."""
    git, sha = snapshot.git, snapshot.sha
    discovered = discover(git, sha, snapshot.rules, scans.scanner.language_of)
    file_paths = [p.path for p in discovered.prompts]
    found = _code_prompts(scans, git, discovered, set(file_paths))
    code_paths = sorted({c.file for c in found.values()})
    paths = list(dict.fromkeys(file_paths + code_paths))
    commits = git.main_line(sha) if paths else []
    by_path = build_index(commits, paths)
    histories = {p: by_path[p] for p in file_paths}
    if found:
        older = scans.get(git, [(v.path, v.blob) for p in code_paths for v in by_path[p].versions])
        for pid, c in found.items():
            histories[pid] = code_history(by_path[c.file], c.key, older)

    def text_differs(asked: list[tuple[VersionRecord, str | None]]) -> list[bool]:
        pairs = [(v.path, b) for v, blob in asked for b in (v.blob, blob) if b is not None]
        got = scans.get(git, pairs)
        out: list[bool] = []
        for version, blob in asked:
            assert version.key is not None
            ours = text_of(got[(version.path, version.blob)], version.key)
            theirs = None if blob is None else text_of(got[(version.path, blob)], version.key)
            out.append(ours is None or theirs is None or ours != theirs)
        return out

    apply_marks(git, sha, commits, histories, discovered.config.tag_pattern, text_differs)
    by_rev = {(v.prompt_id, v.sha): v for h in histories.values() for v in h.versions}
    owners = {(v.prompt_id, v.sha): pid for pid, h in histories.items() for v in h.versions}
    return _Indexed(discovered, histories, by_rev, owners, found)


def _review_items(
    git: Git, discovered: Discovered, found: dict[str, CodePrompt]
) -> dict[str, ReviewItem]:
    """What the model review is shown of each uncertain prompt in code (design §18.3): its text
    and the code around it, from its file at the snapshot (one batch read). The repo's `confirm`
    / `ignore` lists settled theirs already: they are never uncertain. Their files are read
    once more (the scan cache keeps candidates, not sources)."""
    uncertain = {pid: c for pid, c in sorted(found.items()) if c.detected_by == "uncertain"}
    if not uncertain:
        return {}
    blobs = {f.path: f.blob for f in discovered.code_files}
    raw = git.read_blobs({blobs[c.file] for c in uncertain.values()}, MAX_READ)
    items: dict[str, ReviewItem] = {}
    for pid, c in uncertain.items():
        source = raw[blobs[c.file]] or b""  # a scanned file is under the read limit
        candidate = c.candidate
        items[pid] = review_item(
            candidate.text,
            source.decode("utf-8", "replace"),
            candidate.line_start,
            candidate.line_end,
        )
    return items


def _code_prompts(
    scans: Scans, git: Git, discovered: Discovered, taken: set[str]
) -> dict[str, CodePrompt]:
    """The listed prompts in code at the snapshot, by id: scored, then the repo's `confirm` /
    `ignore` and the score's band decide (design §18.2). An id equal to a prompt file's path
    (or to an earlier id) is skipped, so every id names one prompt."""
    code = discovered.config.code
    confirm, ignore = set(code.confirm), set(code.ignore)
    at_snapshot = scans.get(git, [(f.path, f.blob) for f in discovered.code_files])
    found: dict[str, CodePrompt] = {}
    for f in discovered.code_files:
        for key, candidate in at_snapshot[(f.path, f.blob)].items():
            pid = prompt_id(f.path, key)
            if pid in taken:
                continue
            scored = score(candidate)
            detected = verdict(pid, scored, confirm, ignore)
            if detected is not None:
                taken.add(pid)
                found[pid] = CodePrompt(f.path, key, candidate, scored, detected)
    return found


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


def _is_text(raw: bytes) -> bool:
    return b"\x00" not in raw[:TEXT_PROBE]


def _too_large(what: str) -> TooLarge:
    return TooLarge(f"{what} is over {MAX_READ // (1024 * 1024)} MB")


def _text(raw: bytes, what: str) -> str:
    if not _is_text(raw):
        raise NotText(f"{what} is not text (a NUL byte in its first 8 KB)")
    return raw.decode("utf-8", "replace")


@dataclass(frozen=True)
class _Read:
    """What a compare needs of a draft side: its text read here, as a version's Content."""

    text: str
    tokens: TokenCount
    variables: Variables | None


_Side = Content | _Read
"""What a compare needs of one side: a version's Content, or a draft's text read here."""


def _variables(path: str, text: str, *, code: bool) -> Variables | None:
    """A prompt's template variables: placeholders for a prompt in code, else Jinja's when it is
    a template (design §10, §18.4)."""
    if code:
        return template.analyze_code(text)
    return template.analyze(text) if template.is_template(path, text) else None


class History:
    """History reads for every open repo, cached per snapshot."""

    def __init__(
        self,
        counter: Counter,
        *,
        scanner: Scanner | None = None,
        reviewer: Reviewer | None = None,
        review_on_build: bool = True,
        cache_size: int = CACHE_SNAPSHOTS,
    ) -> None:
        """`counter`: the token estimate for content and diffs (design §11). `scanner`: finds
        prompts in source files (design §18.1); default the tree-sitter scanner. `reviewer`: the
        model review of uncertain prompts in code (§18.3); None lists them as "uncertain"."""
        self._counter = counter
        self._scans = Scans(scanner or DefaultScanner())
        self._reviewer = reviewer
        self._review_on_build = review_on_build  # False in served mode (see the module's doc)
        self._cache: OrderedDict[tuple[Path, str, str], _Indexed] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()  # guards the cache and the per-key build locks only
        self._building: dict[tuple[Path, str, str], threading.Lock] = {}

    def _indexed(self, snapshot: Snapshot) -> _Indexed:
        """The index of a snapshot (and its tag state), built once: a second request for the same
        key waits for that build; requests for other repos or snapshots never wait on it. A build
        prepares the model review's items and submits them when `review_on_build` (§18.3)."""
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
            built = _index(snapshot, self._scans)
            if self._reviewer is not None:
                built.reviews = _review_items(snapshot.git, built.discovered, built.code)
                if self._review_on_build:
                    self._reviewer.submit(built.reviews.values())
            with self._lock:
                self._cache[key] = built
                while len(self._cache) > self._cache_size:
                    self._cache.popitem(last=False)
                self._building.pop(key, None)
            return built

    def request_reviews(self, snapshot: Snapshot) -> None:
        """Submit the snapshot's uncertain prompts in code for review (served mode's background
        pass; reviewed ones are skipped by the reviewer's store)."""
        if self._reviewer is not None:
            self._reviewer.submit(self._indexed(snapshot).reviews.values())

    @staticmethod
    def _worktree(snapshot: Snapshot, paths: list[str]) -> dict[str, WorktreeState]:
        """Working-copy changes, only when the snapshot is the checked-out HEAD (design §8.4)."""
        safe = [p for p in paths if normal_relative(p)]
        if not snapshot.worktree or not safe:
            return {}
        if snapshot.git.resolve_commit("HEAD") != snapshot.sha:
            return {}
        return snapshot.git.worktree_changes(safe)

    def _code_worktree(
        self,
        snapshot: Snapshot,
        indexed: _Indexed,
        ids: list[str],
        states: dict[str, WorktreeState] | None = None,
    ) -> dict[str, WorktreeState]:
        """Prompts in code whose text differs in the working copy: their file is modified and
        the candidate's text there is another ("modified"), or the file or the candidate is gone
        ("deleted"). A file on disk that cannot be scanned (too large, not text) counts as
        modified; its content read then says why. `states`: the files' working-copy states when
        the caller asked git already."""
        codes = {pid: indexed.code[pid] for pid in ids}
        if states is None:
            states = self._worktree(snapshot, sorted({c.file for c in codes.values()}))
        on_disk: dict[str, Keyed | None] = {}
        out: dict[str, WorktreeState] = {}
        for pid, c in codes.items():
            state = states.get(c.file)
            if state is None:
                continue
            if state == "deleted":
                out[pid] = "deleted"
                continue
            if c.file not in on_disk:
                on_disk[c.file] = self._scan_worktree(snapshot, c.file)
            candidates = on_disk[c.file]
            if candidates is None:
                out[pid] = "modified"
            elif (text := text_of(candidates, c.key)) is None:
                out[pid] = "deleted"
            elif text != c.candidate.text:
                out[pid] = "modified"
        return out

    def _scan_worktree(self, snapshot: Snapshot, path: str) -> Keyed | None:
        """A source file's candidates on disk; None when it is too large or not text. Gone
        meanwhile: an empty scan (its prompts read as deleted)."""
        try:
            raw = _read_worktree(snapshot.root, path)
        except NotFound:
            return {}
        except NotText:
            return None
        if raw is None or not _is_text(raw):
            return None
        return self._scans.of_bytes(path, _worktree_name(raw), raw)

    def _history(self, snapshot: Snapshot, path: str) -> PromptHistory:
        history = self._indexed(snapshot).histories.get(path)
        if history is None:
            raise NotFound(f"{path!r} is not a prompt at this snapshot")
        return history

    def _version(self, snapshot: Snapshot, path: str, rev: str) -> VersionRecord:
        """The allow-list for a commit rev (design §13.4): `path` is a prompt's id at that
        version (as `versions` lists it) or the prompt's id at the snapshot, and `rev` is one of
        that prompt's versions. A prompt file's id is its path; a prompt in code's, path#symbol."""
        indexed = self._indexed(snapshot)
        version = indexed.by_rev.get((path, rev))
        if version is None and path in indexed.histories:
            version = next((v for v in indexed.histories[path].versions if v.sha == rev), None)
        if version is None:
            raise NotFound(f"{rev!r} is not a version of {path!r} at this snapshot")
        return version

    def prompts(self, snapshot: Snapshot) -> PromptList:
        indexed = self._indexed(snapshot)
        files = {pid for pid in indexed.histories if pid not in indexed.code}
        sources = {c.file for c in indexed.code.values()}
        states = self._worktree(snapshot, sorted(files | sources))  # one `git status`
        changed = {p: s for p, s in states.items() if p in files}
        changed |= self._code_worktree(snapshot, indexed, list(indexed.code), states)
        rows = [
            row
            for pid, h in indexed.histories.items()
            if (row := self._summary(pid, h, indexed, pid in changed)) is not None
        ]
        rows.sort(key=lambda r: (r.path, r.kind != "file", r.line or 0, r.id))
        return PromptList(
            at=snapshot.sha,
            prompts=rows,
            config_source=indexed.discovered.config_source,
            config_error=indexed.discovered.config_error,
        )

    def _summary(
        self, pid: str, h: PromptHistory, indexed: _Indexed, modified: bool
    ) -> PromptSummary | None:
        """A prompt's row; None for a candidate the model review said is not a prompt (it is
        not listed, though its id stays valid at this snapshot, as any scanned candidate's)."""
        code = indexed.code.get(pid)
        summary = PromptSummary(
            path=h.path,
            id=pid,
            versions=len(h.versions),
            last_change=h.versions[0].date if h.versions else "",
            latest_mark=h.latest_mark,
            modified=modified,
        )
        if code is None:
            return summary
        c = code.candidate
        reasons = list(code.scored.reasons)
        detected_by: DetectedBy | Literal["model"] = code.detected_by
        if code.detected_by == "config":
            reasons.append(CONFIRMED)
        item = indexed.reviews.get(pid)  # none without a reviewer
        if item is not None and self._reviewer is not None:  # never calls: looks up, at most
            verdict = self._reviewer.lookup(item)
            if verdict is None:
                if self._reviewer.pending(item):
                    reasons.append(REVIEW_PENDING)
            elif not verdict.is_prompt:
                return None
            else:
                detected_by = "model"
                reasons.append(f"model: {verdict.kind} — {verdict.reason}")
        return summary.model_copy(
            update={
                "kind": "code",
                "language": c.language,
                "symbol": c.symbol,
                "line": c.line_start,
                "confidence": code.scored.value,  # the static score, whatever the review said
                "detected_by": detected_by,
                "reasons": reasons,
            }
        )

    def versions(self, snapshot: Snapshot, path: str) -> VersionList:
        history = self._history(snapshot, path)
        indexed = self._indexed(snapshot)
        code = indexed.code.get(path)
        if code is not None:
            state = self._code_worktree(snapshot, indexed, [path]).get(path)
        else:
            state = self._worktree(snapshot, [path]).get(path)
        rows: list[Version] = []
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
                    path=path if code is None else code.file,
                    id=path,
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
                id=v.prompt_id,
                marks=history.marks.get(v.sha, []),
                tokens=None,
            )
            for i, v in enumerate(history.versions)
        )
        return VersionList(
            at=snapshot.sha,
            path=history.path,
            id=path,
            versions=rows,
            history_start=history.history_start,
        )

    def content(self, snapshot: Snapshot, path: str, rev: str) -> Content:
        if rev == WORKTREE:
            self._history(snapshot, path)
            indexed = self._indexed(snapshot)
            code = indexed.code.get(path)
            if code is not None:
                if self._code_worktree(snapshot, indexed, [path]).get(path) != "modified":
                    raise NotFound(f"{path!r} has no working-copy change to show")
                raw = _read_worktree(snapshot.root, code.file)
                name = _worktree_name(raw) if raw is not None else ""
                return self._code_content(snapshot, path, rev, code.file, code.key, raw, name)
            if self._worktree(snapshot, [path]).get(path) != "modified":
                raise NotFound(f"{path!r} has no working-copy change to show")
            raw, blob = _read_worktree(snapshot.root, path), None
        else:
            version = self._version(snapshot, path, rev)
            raw = snapshot.git.read_blob(version.blob, MAX_READ)
            if version.key is not None:
                return self._code_content(
                    snapshot, version.prompt_id, rev, version.path, version.key, raw, version.blob
                )
            path = version.path  # where the text lives at that version
            blob = version.blob
        if raw is None:
            raise _too_large(f"{path} at {rev[:12]}")
        text = _text(raw, f"{path} at {rev[:12]}")
        return Content(
            at=snapshot.sha,
            path=path,
            id=path,
            rev=rev,
            text=text,
            blob=blob,
            tokens=self._counter.count(text),
            variables=_variables(path, text, code=False),
        )

    def _code_content(
        self,
        snapshot: Snapshot,
        pid: str,
        rev: str,
        file: str,
        key: Key,
        raw: bytes | None,
        name: str,
    ) -> Content:
        """A prompt in code at a version: the candidate's text from its file's bytes (`name`: the
        blob sha, or the working copy's content hash), and the code around it."""
        if raw is None:
            raise _too_large(f"{file} at {rev[:12]}")
        source = _text(raw, f"{file} at {rev[:12]}")
        hit = find(self._scans.of_bytes(file, name, raw), key)
        if hit is None:
            raise NotFound(f"{pid!r} is not in {file} at {rev[:12]}")
        candidate = hit[1]
        return Content(
            at=snapshot.sha,
            path=file,
            id=pid,
            rev=rev,
            text=candidate.text,
            blob=None if rev == WORKTREE else name,
            tokens=self._counter.count(candidate.text),
            variables=_variables(file, candidate.text, code=True),
            code_context=code_context(source, candidate.line_start, candidate.line_end),
        )

    def diff(
        self,
        snapshot: Snapshot,
        left: Side | DraftSide,
        right: Side | DraftSide,
        *,
        context: int = 3,
    ) -> Diff:
        """Two sides compared (design §9-§11), each a readable version checked like `content`
        (allow-list first) or, from the draft routes, a draft (design §21.3; at most one, §21.6).
        Either may be a prompt file or a prompt in code."""
        if isinstance(left, DraftSide) and isinstance(right, DraftSide):
            raise BadDraft("at most one side of a draft diff is a draft")
        return _compared(
            snapshot.sha, self._side(snapshot, left), self._side(snapshot, right), context
        )

    def _side(self, snapshot: Snapshot, side: Side | DraftSide) -> tuple[Side | DraftRef, _Side]:
        """One side read, and how the answer names it: a draft by its label, never its text."""
        if isinstance(side, DraftSide):
            read = self._draft_read(snapshot, side.path, side.text)
            return DraftRef(path=side.path, draft=True), read
        return side, self.content(snapshot, side.path, side.rev)

    # --- drafts (design §21.3): text from the browser, computed on and never stored. The request
    # models check a draft's size and label before any route runs; a known side goes through
    # `content`, so the allow-list runs before anything is read.

    def draft_analyze(self, snapshot: Snapshot, path: str, text: str) -> DraftAnalysis:
        """The editor's footer: tokens and variables of a draft."""
        read = self._draft_read(snapshot, path, text)
        return DraftAnalysis(tokens=read.tokens, variables=read.variables)

    def draft_patch(self, snapshot: Snapshot, base: Side | None, path: str, text: str) -> str:
        """The patch `git apply` takes to turn `base` (a version, or the working copy for
        `WORKTREE`) into the draft at `path`; a new file when `base` is None. A prompt in code
        has none: its draft exports text only (design §21.1) — NotAFile; nor has a new prompt
        labelled as one, as a new prompt is a file."""
        if base is None:
            if parse_id(path) is not None:
                raise NotAFile(f"{path!r} names a prompt in code: a new prompt is a file")
            return make_patch(path, None, text)
        version = self.content(snapshot, base.path, base.rev)
        if version.code_context is not None:
            raise NotAFile(f"{base.path!r} is a prompt in code: its draft has no patch")
        return make_patch(path, version.text, text)

    # --- the assistant's inputs (design §20.5): each version side goes through `content`, so
    # the allow-list runs before anything is read, and before the route touches any budget; a
    # draft side (design §21.6) is read from its text alone, its label never opened. Each
    # returns the parts that name the input for the answer store (`assist.answer_id`; the route
    # stores no answer on a draft), and the input itself to build on a miss only: the diff is
    # never computed for a stored answer.

    def change_input(
        self, snapshot: Snapshot, left: Side | DraftSide, right: Side | DraftSide
    ) -> tuple[list[str], Callable[[], ChangeInput]]:
        """A change for `review_change`: both texts, their diff, variables and tokens, the
        subjects of the versions between them (none when a side is a draft), the code around
        the right side (around the left when the right is a draft: the version it edits). Its
        parts: each side's identity, the subjects, the code context."""
        if isinstance(left, DraftSide) and isinstance(right, DraftSide):
            raise BadDraft("at most one side is a draft")
        _, a = self._side(snapshot, left)
        _, b = self._side(snapshot, right)
        subjects: list[str] = []
        if isinstance(left, Side) and isinstance(right, Side):
            subjects = self._subjects(snapshot, left, right)
        # the code around the right side; a draft on the right borrows the version it edits'
        code = _code_text(_context(a) if isinstance(right, DraftSide) else _context(b))

        def build() -> ChangeInput:
            diff = diff_texts(a.text, b.text, context=ASSIST_CONTEXT)  # no Diff model built
            return ChangeInput(
                left_text=a.text,
                right_text=b.text,
                diff_text=unified_text(diff, MAX_DIFF),
                subjects=subjects,
                variables=template.compare(a.variables, b.variables),
                tokens=TokenDelta(left=a.tokens, right=b.tokens),
                code_context=code,
            )

        return [_identity(a), _identity(b), json.dumps(subjects), code or ""], build

    def improve_input(
        self, snapshot: Snapshot, side: Side | DraftSide
    ) -> tuple[list[str], Callable[[], ImproveInput]]:
        """One version or draft for `improve`: its text, variables, tokens, the code around a
        version in code (a draft has none: its label is never opened)."""
        _, read = self._side(snapshot, side)
        code = _code_text(_context(read))
        return [_identity(read), code or ""], lambda: ImproveInput(
            read.text, read.variables, read.tokens, code
        )

    def _subjects(self, snapshot: Snapshot, left: Side, right: Side) -> list[str]:
        """The subjects of the prompt's versions after `left` up to `right`, oldest first: only
        when both are commits of one prompt and left is the older (design §20.9); else none."""
        if WORKTREE in (left.rev, right.rev):
            return []
        old = self._version(snapshot, left.path, left.rev)
        new = self._version(snapshot, right.path, right.rev)
        if old.pos <= new.pos:  # pos 0 is the snapshot: left is not older
            return []
        indexed = self._indexed(snapshot)
        owner = indexed.owners[(old.prompt_id, old.sha)]
        if indexed.owners[(new.prompt_id, new.sha)] != owner:
            return []  # two different prompts
        between = [v for v in indexed.histories[owner].versions if new.pos <= v.pos < old.pos]
        return [v.subject for v in reversed(between)]

    def _draft_read(self, snapshot: Snapshot, path: str, text: str) -> _Read:
        """A draft read as its label names it: the id of a prompt in code at the snapshot (as an
        edit of one is labelled, `path#symbol`) reads placeholders, as that prompt's content
        does; any other label, a prompt file's path with a `#` in it included, file rules."""
        code = parse_id(path) is not None and path in self._indexed(snapshot).code
        variables = _variables(path, text, code=code)
        return _Read(text=text, tokens=self._counter.count(text), variables=variables)


def _compared(
    at: str,
    left: tuple[Side | DraftRef, _Side],
    right: tuple[Side | DraftRef, _Side],
    context: int,
) -> Diff:
    """Two read sides compared (design §9-§11), each named as the request named it."""
    (left_ref, a), (right_ref, b) = left, right
    text = diff_texts(a.text, b.text, context=context)
    return Diff(
        at=at,
        left=left_ref,
        right=right_ref,
        summary=text.summary,
        newline_style_changed=text.newline_style_changed,
        coarse=text.coarse,
        inline_skipped=text.inline_skipped,
        hunks=text.hunks,
        variables=template.compare(a.variables, b.variables),
        tokens=TokenDelta(left=a.tokens, right=b.tokens),
    )


def _context(read: _Side) -> CodeContext | None:
    """The code around a version in code; a draft has none."""
    return read.code_context if isinstance(read, Content) else None


def _identity(read: _Side) -> str:
    """What names a side's text for the answer store: a prompt file version's blob; else (the
    working copy, which has no blob, a prompt in code, whose blob is its whole file's, or a
    draft) the sha256 of the text itself."""
    if isinstance(read, Content) and read.blob is not None and read.code_context is None:
        return read.blob
    return "text:" + hashlib.sha256(read.text.encode()).hexdigest()


def _code_text(context: CodeContext | None) -> str | None:
    """The code around a prompt in code as the model is shown it (`review.context_of`: the
    string's first and last line with up to 9 lines either side), from the lines its Content
    carries (10 either side)."""
    if context is None:
        return None
    first = context.string_first - context.first_line + 1
    last = context.string_last - context.first_line + 1
    return context_lines(context.lines, first, last)


def _worktree_name(raw: bytes) -> str:
    """A working-copy file's cache name: never a blob sha, so never confused with one."""
    return "worktree:" + hashlib.sha256(raw).hexdigest()


def code_context(source: str, first: int, last: int) -> CodeContext:
    """The lines of `source` around a string on lines `first`..`last` (1-based), up to
    CONTEXT_LINES above and below (design §18.5)."""
    lines = source_lines(source)
    start = max(1, first - CONTEXT_LINES)
    end = min(len(lines), last + CONTEXT_LINES)
    return CodeContext(
        first_line=start, lines=lines[start - 1 : end], string_first=first, string_last=last
    )
