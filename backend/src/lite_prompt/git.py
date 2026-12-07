"""The only module that runs git (backend AGENTS.md, design §8.6).

Every call is an argument list (never a shell) with a timeout, `--no-pager`, unquoted UTF-8 paths
and fsmonitor off, in an environment that takes no optional locks (no index refresh is written),
never prompts for credentials and allows only https transports. Lookups that can answer "absent"
are named methods, each knowing which exit code means absent.
"""

import hashlib
import logging
import os
import re
import signal
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal, NamedTuple

from lite_prompt.errors import GitError, GitMissing, GitTimeout, RepoTooLarge

log = logging.getLogger(__name__)

GIT_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ALLOW_PROTOCOL": "https",
}
PREFIX = ("--no-pager", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false")
MAX_TREE_BYTES = 64 * 1024 * 1024  # `ls-tree -r` output read at most (about 600 000 entries)
WATCH_EVERY = 0.25  # seconds between a long call's `watch` checks (a clone's size, §19.2)
BATCH_FETCH_TIMEOUT = 300.0  # one fetch of a cache clone's missing blobs (design §6, §18.1)
# `git rev-parse --local-env-vars` (2.55): variables that select another repository or inject
# configuration. Dropped from the launching environment (a git hook, a script may set them);
# GIT_CONFIG_GLOBAL / _NOSYSTEM stay, the user's own config holds their credentials.
LOCAL_ENV_VARS = frozenset(
    """GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT
    GIT_OBJECT_DIRECTORY GIT_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE GIT_GRAFT_FILE
    GIT_INDEX_FILE GIT_NO_REPLACE_OBJECTS GIT_REPLACE_REF_BASE GIT_PREFIX GIT_SHALLOW_FILE
    GIT_COMMON_DIR""".split()
)
# lite-prompt's own variables never reach a git call by inheritance: a local repo's configured
# programs (clean filters git runs on reads) would see its secrets (GitHub token, proxy secret,
# the assistant's codes, which must be named LITE_PROMPT_*). Git needs none of them; a GitHub
# cache clone's calls get the token back explicitly (`Git(env=...)`, github.py). Nor do the
# model keys, under whatever names the deploy config gives them: the start names those
# (`hide_from_git`).
OWN_ENV_PREFIX = "LITE_PROMPT_"
_HIDDEN: frozenset[str] = frozenset()
MIN_VERSION = (2, 40)
ABSENT = 1  # the exit code of `rev-parse --verify -q`, `symbolic-ref -q`, `show-ref --verify -q`
FULL_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")  # sha-1 or sha-256 object names
# One main-line pass (design §8.1). --root: the first commit's additions even under
# log.showRoot=false; the --no-* flags keep the user's and the repo's configuration (external diff,
# textconv, signature checks, colour) out of a call whose output is parsed.
MAIN_LINE_ARGS = (
    "log",
    "--first-parent",
    "--diff-merges=first-parent",
    "-M",
    "--raw",
    "-z",
    "--no-abbrev",
    "--root",
    "--no-ext-diff",
    "--no-textconv",
    "--no-show-signature",
    "--no-color",
    "--encoding=UTF-8",
    # sha, parents, date, author, subject: the two free-text fields last, the subject at the end
    "--format=%x1e%H%x1f%P%x1f%aI%x1f%an%x1f%s",
)


class Change(NamedTuple):
    """One `--raw` entry: status letter (A M D R T …, rename score dropped), modes, blobs, paths
    (equal unless renamed)."""

    status: str
    old_mode: str
    new_mode: str
    old_blob: str
    new_blob: str
    old_path: str
    new_path: str


@dataclass(frozen=True)
class LogCommit:
    sha: str
    parents: tuple[str, ...]
    date: str  # ISO 8601 author date
    author: str
    subject: str
    changes: tuple[Change, ...]

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1


class TreeEntry(NamedTuple):
    mode: str
    type: str
    object: str
    path: str


class TagRef(NamedTuple):
    name: str  # without refs/tags/
    commit: str  # the commit it names, peeled for an annotated tag


WorktreeState = Literal["modified", "deleted"]


def parse_main_line(raw: str) -> list[LogCommit]:
    """Parse `MAIN_LINE_ARGS` output. Positional: a header token, then `:meta` tokens each
    followed by one path (two for a rename or copy), so no path or subject text can be mistaken
    for a separator."""
    tokens = raw.split("\x00")
    commits: list[LogCommit] = []
    i = 0
    while i < len(tokens):
        token = tokens[i].lstrip("\n")
        i += 1
        if not token:
            continue
        if not token.startswith("\x1e"):
            raise GitError(f"unexpected git log output near {token[:40]!r}")
        sha, parents, date, author, subject = token[1:].split("\x1f", 4)
        changes: list[Change] = []
        while i < len(tokens) and tokens[i].lstrip("\n").startswith(":"):
            meta = tokens[i].lstrip("\n")[1:].split(" ")
            old_mode, new_mode, old_blob, new_blob, status = meta[:5]
            letter = status[:1]
            old_path = tokens[i + 1]
            if letter in ("R", "C"):
                new_path = tokens[i + 2]
                i += 3
            else:
                new_path = old_path
                i += 2
            changes.append(
                Change(letter, old_mode, new_mode, old_blob, new_blob, old_path, new_path)
            )
        commits.append(
            LogCommit(sha, tuple(parents.split()), date, author, subject, tuple(changes))
        )
    return commits


def parse_ls_tree(raw: str) -> list[TreeEntry]:
    """Parse `ls-tree -z` output: `<mode> SP <type> SP <object> TAB <path> NUL`."""
    entries = []
    for record in raw.split("\x00"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode, kind, obj = meta.split(" ")
        entries.append(TreeEntry(mode, kind, obj, path))
    return entries


def parse_status(raw: str) -> dict[str, WorktreeState]:
    """Parse `status --porcelain=v2 -z`: each changed path, "deleted" when it is gone from the
    working copy or the index, else "modified" (differs from HEAD, staged or not)."""
    tokens = raw.split("\x00")
    states: dict[str, WorktreeState] = {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token:
            continue
        kind = token[0]
        if kind == "1":
            fields = token.split(" ", 8)
        elif kind == "2":
            fields = token.split(" ", 9)
            states[tokens[i]] = "deleted"  # the rename's source is gone
            i += 1
        elif kind == "u":
            fields = token.split(" ", 10)
        else:  # "?" / "!" (not asked for) and anything newer git may add
            continue
        xy, path = fields[1], fields[-1]
        states[path] = "deleted" if "D" in xy else "modified"
    return states


def hide_from_git(names: Iterable[str]) -> None:
    """Keep the variables `names` from every git call from now on: the model keys a deploy
    config names (design §20.3). The start calls it before any git call."""
    global _HIDDEN
    _HIDDEN = _HIDDEN | frozenset(names)


def git_environment() -> dict[str, str]:
    """The environment every git call runs in (design §8.6)."""
    kept = {
        k: v
        for k, v in os.environ.items()
        if k not in LOCAL_ENV_VARS
        and k not in _HIDDEN
        and not k.startswith(OWN_ENV_PREFIX)
        and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }
    return kept | GIT_ENV


class Git:
    def __init__(
        self,
        cwd: Path,
        *,
        executable: str = "git",
        timeout: float = 10.0,
        env: Mapping[str, str] | None = None,
        promisor: bool = False,
    ) -> None:
        """`env` is added last, over GIT_ENV: a GitHub cache clone's transports and credential
        helper (github.py). `promisor`: a blobless cache clone, whose missing blobs `read_blobs`
        fetches in one request first (lite-prompt's own clones only, AGENTS.md rule 1)."""
        self.cwd = cwd
        self.executable = executable
        self.timeout = timeout
        self.env = dict(env or {})
        self.promisor = promisor

    def _argv(self, args: tuple[str, ...]) -> list[str]:
        return [self.executable, *PREFIX, *args]

    def _env(self) -> dict[str, str]:
        """Every git process's environment: the hardened base, then this runner's additions
        (a cache clone's transports and credential helper). Both paths below use it."""
        return git_environment() | self.env

    def _run(
        self,
        args: tuple[str, ...],
        stdin: str | None = None,
        watch: Callable[[], None] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """In its own process group: a timeout stops git and everything it started (a clone's
        transport and index-pack), so nothing keeps writing into a directory the caller then
        removes (design §19.2). `watch` runs every WATCH_EVERY seconds while git does; if it
        raises, git is stopped the same way and the exception propagates."""
        try:
            proc = subprocess.Popen(
                self._argv(args),
                cwd=self.cwd,
                env=self._env(),
                stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise GitMissing(f"git executable not found: {self.executable}") from exc
        deadline = time.monotonic() + self.timeout
        with proc:
            while True:
                left = deadline - time.monotonic()
                try:
                    out, err = proc.communicate(
                        stdin, timeout=min(left, WATCH_EVERY) if watch else left
                    )
                    break
                except subprocess.TimeoutExpired as exc:
                    stdin = None  # sent with the first call; a retry must not send it again
                    try:
                        if time.monotonic() >= deadline:
                            raise GitTimeout(f"git {_command(args)} timed out") from exc
                        if watch is not None:
                            watch()
                    except BaseException:
                        _kill_group(proc)
                        proc.communicate()
                        raise
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    def _output(
        self,
        args: tuple[str, ...],
        *,
        absent_ok: bool,
        stdin: str | None = None,
        watch: Callable[[], None] | None = None,
    ) -> str | None:
        done = self._run(args, stdin, watch)
        if done.returncode == 0:
            return done.stdout
        if absent_ok and done.returncode == ABSENT:
            return None
        raise GitError(f"git {_command(args)} failed (exit {done.returncode})", done.stderr)

    def run(
        self, *args: str, stdin: str | None = None, watch: Callable[[], None] | None = None
    ) -> str:
        """stdout of `git <args>`; GitError (with stderr) on a non-zero exit. `watch`: see
        `_run`."""
        out = self._output(args, absent_ok=False, stdin=stdin, watch=watch)
        assert out is not None
        return out

    def ls_tree(self, sha: str) -> list[TreeEntry]:
        """Every file at `sha`: mode, type and object name only — no sizes, so no blob is read
        (design §7; `--long` would fetch every blob on a partial clone)."""
        out = self._read_limited(("ls-tree", "-r", "-z", "--full-tree", _sha(sha)), MAX_TREE_BYTES)
        if out is None:  # read up to the cap, never held whole (Codex P8)
            raise RepoTooLarge(
                f"this repository has too many files to list (its file list is over "
                f"{MAX_TREE_BYTES // (1024 * 1024)} MB)"
            )
        return parse_ls_tree(out.decode("utf-8", "replace"))

    def main_line(self, sha: str) -> list[LogCommit]:
        """The first-parent chain from `sha`, newest first, each commit with its diff against its
        first parent (design §8.1)."""
        return parse_main_line(self.run(*MAIN_LINE_ARGS, _sha(sha)))

    def tags_fingerprint(self) -> str:
        """A short hash of every tag and what it points at: the index's cache key includes it, so a
        tag created or fetched while the branch sha stays the same reaches the marks."""
        out = self.run("for-each-ref", "--format=%(refname)%00%(objectname)", "refs/tags/")
        return hashlib.sha256(out.encode()).hexdigest()[:16]

    def tags_reachable(self, sha: str) -> list[TagRef]:
        """Tags whose commit is reachable from `sha`, annotated ones peeled. A tag naming no commit
        (a tree, a blob, a tag of a tag) is skipped."""
        out = self.run(
            "for-each-ref",
            f"--merged={_sha(sha)}",
            "--format=%(refname)%00%(objecttype)%00%(objectname)%00%(*objecttype)%00%(*objectname)",
            "refs/tags/",
        )
        tags = []
        for line in _lines(out):
            refname, kind, obj, peeled_kind, peeled = line.split("\x00")
            name = refname.removeprefix("refs/tags/")
            if kind == "commit":
                tags.append(TagRef(name, obj))
            elif kind == "tag" and peeled_kind == "commit":
                tags.append(TagRef(name, peeled))
        return tags

    def parents(self, commits: Iterable[str]) -> dict[str, tuple[str, ...]]:
        """Every ancestor of `commits` (themselves included) with its parents, from one
        `rev-list --parents` (shas on stdin, so the count is not bounded by argv)."""
        stdin = "".join(f"{_sha(c)}\n" for c in commits)
        out = self.run("rev-list", "--parents", "--stdin", stdin=stdin)
        graph: dict[str, tuple[str, ...]] = {}
        for line in _lines(out):
            sha, *parents = line.split(" ")
            graph[sha] = tuple(parents)
        return graph

    def objects_at(self, specs: list[tuple[str, str]]) -> list[str | None]:
        """For each (commit sha, path): the object name at that path in that commit, or None when
        absent; one `cat-file --batch-check` for all of them. Paths must not contain a newline
        (the answer is line-based)."""
        if not specs:
            return []
        for _, path in specs:
            if "\n" in path or "\x00" in path:
                raise ValueError(f"path not answerable by --batch-check: {path!r}")
        stdin = "".join(f"{_sha(sha)}:{path}\x00" for sha, path in specs)
        out = self.run("cat-file", "--batch-check=%(objectname)", "-z", stdin=stdin)
        lines = _lines(out)
        if len(lines) != len(specs):
            raise GitError(f"cat-file answered {len(lines)} of {len(specs)} lookups")
        return [line if FULL_SHA.fullmatch(line) else None for line in lines]

    def read_blob(self, sha: str, limit: int) -> bytes | None:
        """The blob's bytes, or None when it is larger than `limit` (only `limit + 1` bytes are
        ever read; git is stopped there)."""
        return self._read_limited(("cat-file", "blob", _sha(sha)), limit)

    def _read_limited(self, args: tuple[str, ...], limit: int) -> bytes | None:
        """stdout of `git <args>`, or None when it is longer than `limit` (only `limit + 1` bytes
        are ever read; git is stopped there)."""
        try:
            proc = subprocess.Popen(
                self._argv(args),
                cwd=self.cwd,
                env=self._env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise GitMissing(f"git executable not found: {self.executable}") from exc
        expired = threading.Event()

        def expire() -> None:
            expired.set()
            proc.kill()

        timer = threading.Timer(self.timeout, expire)
        timer.start()
        try:
            assert proc.stdout is not None and proc.stderr is not None
            data = proc.stdout.read(limit + 1)
            too_large = len(data) > limit
            if too_large:
                proc.kill()
            proc.stdout.close()
            stderr = proc.stderr.read().decode("utf-8", "replace")
            proc.wait()
        finally:
            timer.cancel()
        if expired.is_set():
            raise GitTimeout(f"git {_command(args)} timed out")
        if too_large:
            return None
        if proc.returncode != 0:
            raise GitError(f"git {_command(args)} failed (exit {proc.returncode})", stderr)
        return data

    def read_blobs(self, shas: Iterable[str], limit: int) -> dict[str, bytes | None]:
        """Many blobs from one `cat-file --batch` (design §8.2): each one's bytes, or None when
        it is larger than `limit` or not a blob. The timeout bounds the wait for each object, not
        the whole batch; a missing object is a GitError."""
        wanted = list(dict.fromkeys(_sha(s) for s in shas))
        if not wanted:
            return {}
        if self.promisor:
            self._fetch_missing(wanted)
        args = ("cat-file", "--batch")
        try:
            proc = subprocess.Popen(
                self._argv(args),
                cwd=self.cwd,
                env=self._env(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                # its own process group: a timeout stops git and anything it started (a lazy
                # fetch in a partial clone), so no child keeps the pipe open
                start_new_session=True,
            )
        except FileNotFoundError as exc:
            raise GitMissing(f"git executable not found: {self.executable}") from exc
        assert proc.stdin is not None and proc.stdout is not None
        stdin, stdout = proc.stdin, proc.stdout

        def stop() -> None:
            _kill_group(proc)

        def feed() -> None:
            try:
                for sha in wanted:
                    stdin.write(f"{sha}\n".encode())
                stdin.close()
            except OSError:  # git was stopped (timeout) or died: the reader reports it
                pass

        progress = threading.Event()
        finished = threading.Event()
        expired = threading.Event()

        def watch() -> None:
            while not finished.is_set():
                if not progress.wait(self.timeout):
                    if finished.is_set():
                        return
                    expired.set()
                    stop()
                    return
                progress.clear()

        writer = threading.Thread(target=feed, daemon=True)
        watchdog = threading.Thread(target=watch, daemon=True)
        writer.start()
        watchdog.start()
        out: dict[str, bytes | None] = {}
        try:
            for sha in wanted:
                header = stdout.readline().decode("utf-8", "replace").split()
                progress.set()
                if len(header) != 3:
                    detail = " ".join(header) or "no answer"
                    raise GitError(f"git cat-file --batch: {detail}")
                kind, size = header[1], int(header[2])
                if kind != "blob" or size > limit:
                    _skip(stdout, size + 1, progress)
                    out[sha] = None
                else:
                    data = stdout.read(size)
                    stdout.read(1)  # the LF after the content
                    progress.set()
                    if len(data) != size:
                        raise GitError("git cat-file --batch: output ended early")
                    out[sha] = data
        except (GitError, ValueError) as exc:
            stop()
            if expired.is_set():
                raise GitTimeout(f"git {_command(args)} timed out") from exc
            raise
        finally:
            finished.set()
            progress.set()
            stdout.close()
            proc.wait()
            writer.join()
        if expired.is_set():
            raise GitTimeout(f"git {_command(args)} timed out")
        return out

    def _fetch_missing(self, shas: list[str]) -> None:
        """A blobless cache clone: the objects among `shas` not here yet, fetched in one request
        (the request git's lazy fetch makes per object, made once for all of them). A failure
        is logged; `cat-file` then fetches what is still missing one by one."""
        offline = Git(
            self.cwd,
            executable=self.executable,
            timeout=self.timeout,
            env=self.env | {"GIT_NO_LAZY_FETCH": "1"},
        )
        answers = offline.run("cat-file", "--batch-check", stdin="".join(f"{s}\n" for s in shas))
        missing = [line.split()[0] for line in _lines(answers) if line.endswith(" missing")]
        if not missing:
            return
        fetcher = Git(
            self.cwd, executable=self.executable, timeout=BATCH_FETCH_TIMEOUT, env=self.env
        )
        try:
            fetcher.run(
                "-c",
                "fetch.negotiationAlgorithm=noop",
                "fetch",
                "--no-tags",
                "--no-write-fetch-head",
                "--recurse-submodules=no",
                "--filter=blob:none",
                "--stdin",
                "origin",
                stdin="".join(f"{s}\n" for s in missing),
            )
        except (GitError, GitTimeout) as exc:
            log.warning("fetching %d missing blobs in one batch failed: %s", len(missing), exc)

    def worktree_changes(self, paths: list[str]) -> dict[str, WorktreeState]:
        """Paths among `paths` whose working copy differs from HEAD (design §8.4). Uses the
        repo's own eol / clean filters, as the user's `git status` does; fsmonitor is off and no
        optional lock is taken, so the index is not refreshed on disk. Untracked files and
        submodules are not looked at. Pathspecs are literal (a `*` in a name is a `*`)."""
        out = self.run(
            "--literal-pathspecs",
            "status",
            "--porcelain=v2",
            "-z",
            "--untracked-files=no",
            "--no-renames",
            "--ignore-submodules=all",
            "--",
            *paths,
        )
        wanted = set(paths)
        return {p: s for p, s in parse_status(out).items() if p in wanted}

    def resolve_commit(self, rev: str) -> str | None:
        """The full sha `rev` names, or None when it names no commit."""
        out = self._output(
            ("rev-parse", "--verify", "-q", "--end-of-options", f"{rev}^{{commit}}"),
            absent_ok=True,
        )
        return out.strip() if out is not None else None

    def current_branch(self) -> str | None:
        """The checked-out branch, or None for a detached HEAD."""
        out = self._output(("symbolic-ref", "--short", "-q", "HEAD"), absent_ok=True)
        return out.strip() if out is not None else None

    def has_branch(self, name: str) -> bool:
        return (
            self._output(("show-ref", "--verify", "-q", f"refs/heads/{name}"), absent_ok=True)
            is not None
        )


def _skip(stream: IO[bytes], count: int, progress: threading.Event) -> None:
    """Read and drop `count` bytes (an object too large to keep), a chunk at a time."""
    while count > 0:
        chunk = stream.read(min(count, 1 << 16))
        if not chunk:
            raise GitError("git cat-file --batch: output ended early")
        count -= len(chunk)
        progress.set()


def _lines(out: str) -> list[str]:
    """Newline-separated output (not `splitlines`, which also splits on \\x1c-\\x1e, \\x85 …)."""
    lines = out.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


def _kill_group(proc: "subprocess.Popen[str] | subprocess.Popen[bytes]") -> None:
    """SIGKILL a process started with `start_new_session` and everything it started."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:  # the group is gone (macOS: EPERM once only zombies are left)
        proc.kill()


def _command(args: tuple[str, ...]) -> str:
    """The git subcommand in `args` (the first word that is not a global option)."""
    return next((a for a in args if not a.startswith("-")), args[0])


def _sha(value: str) -> str:
    """Only a full object name ever reaches git as a revision (design §13.5)."""
    if not FULL_SHA.fullmatch(value):
        raise ValueError(f"not a full object name: {value!r}")
    return value


def ensure_git(executable: str = "git", *, timeout: float = 10.0) -> tuple[int, int]:
    """The installed git's (major, minor); GitMissing when absent, hung or older than 2.40."""
    try:
        out = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=git_environment(),  # as every git call: no secret by inheritance
        ).stdout
    except (FileNotFoundError, PermissionError) as exc:
        raise GitMissing(f"git executable not found: {executable}") from exc
    except subprocess.TimeoutExpired as exc:
        raise GitMissing(f"{executable} --version did not answer within {timeout:g} s") from exc
    match = re.search(r"git version (\d+)\.(\d+)", out)
    if match is None:
        raise GitMissing(f"cannot read the git version from {executable!r}: {out.strip()!r}")
    version = (int(match[1]), int(match[2]))
    if version < MIN_VERSION:
        raise GitMissing(
            f"git {version[0]}.{version[1]} is too old; lite-prompt needs git "
            f"{MIN_VERSION[0]}.{MIN_VERSION[1]} or newer"
        )
    return version
