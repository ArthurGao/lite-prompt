"""The only module that runs git (backend AGENTS.md, design §8.6).

Every call is an argument list (never a shell) with a timeout, `--no-pager`, unquoted UTF-8 paths
and fsmonitor off, in an environment that takes no optional locks (no index refresh is written),
never prompts for credentials and allows only https transports. Lookups that can answer "absent"
are named methods, each knowing which exit code means absent.
"""

import hashlib
import os
import re
import subprocess
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NamedTuple

from lite_prompt.errors import GitError, GitMissing, GitTimeout

GIT_ENV = {
    "GIT_OPTIONAL_LOCKS": "0",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_ALLOW_PROTOCOL": "https",
}
PREFIX = ("--no-pager", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false")
# `git rev-parse --local-env-vars` (2.55): variables that select another repository or inject
# configuration. Dropped from the launching environment (a git hook, a script may set them);
# GIT_CONFIG_GLOBAL / _NOSYSTEM stay, the user's own config holds their credentials.
LOCAL_ENV_VARS = frozenset(
    """GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG GIT_CONFIG_PARAMETERS GIT_CONFIG_COUNT
    GIT_OBJECT_DIRECTORY GIT_DIR GIT_WORK_TREE GIT_IMPLICIT_WORK_TREE GIT_GRAFT_FILE
    GIT_INDEX_FILE GIT_NO_REPLACE_OBJECTS GIT_REPLACE_REF_BASE GIT_PREFIX GIT_SHALLOW_FILE
    GIT_COMMON_DIR""".split()
)
# lite-prompt's own secrets never reach a git call by inheritance: a local repo's configured
# programs (clean filters git runs on reads) would see them. A GitHub cache clone's calls get the
# token back explicitly (`Git(env=...)`, github.py).
SECRET_ENV_VARS = frozenset({"LITE_PROMPT_GITHUB_TOKEN", "LITE_PROMPT_PROXY_SECRET"})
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


def git_environment() -> dict[str, str]:
    """The environment every git call runs in (design §8.6)."""
    kept = {
        k: v
        for k, v in os.environ.items()
        if k not in LOCAL_ENV_VARS
        and k not in SECRET_ENV_VARS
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
    ) -> None:
        """`env` is added last, over GIT_ENV: a GitHub cache clone's transports and credential
        helper (github.py)."""
        self.cwd = cwd
        self.executable = executable
        self.timeout = timeout
        self.env = dict(env or {})

    def _argv(self, args: tuple[str, ...]) -> list[str]:
        return [self.executable, *PREFIX, *args]

    def _env(self) -> dict[str, str]:
        """Every git process's environment: the hardened base, then this runner's additions
        (a cache clone's transports and credential helper). Both paths below use it."""
        return git_environment() | self.env

    def _run(
        self, args: tuple[str, ...], stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                self._argv(args),
                cwd=self.cwd,
                env=self._env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                input=stdin,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitMissing(f"git executable not found: {self.executable}") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitTimeout(f"git {_command(args)} timed out") from exc

    def _output(
        self, args: tuple[str, ...], *, absent_ok: bool, stdin: str | None = None
    ) -> str | None:
        done = self._run(args, stdin)
        if done.returncode == 0:
            return done.stdout
        if absent_ok and done.returncode == ABSENT:
            return None
        raise GitError(f"git {_command(args)} failed (exit {done.returncode})", done.stderr)

    def run(self, *args: str, stdin: str | None = None) -> str:
        """stdout of `git <args>`; GitError (with stderr) on a non-zero exit."""
        out = self._output(args, absent_ok=False, stdin=stdin)
        assert out is not None
        return out

    def ls_tree(self, sha: str) -> list[TreeEntry]:
        """Every file at `sha`: mode, type and object name only — no sizes, so no blob is read
        (design §7; `--long` would fetch every blob on a partial clone)."""
        return parse_ls_tree(self.run("ls-tree", "-r", "-z", "--full-tree", _sha(sha)))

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
        args = ("cat-file", "blob", _sha(sha))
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


def _lines(out: str) -> list[str]:
    """Newline-separated output (not `splitlines`, which also splits on \\x1c-\\x1e, \\x85 …)."""
    lines = out.split("\n")
    return lines[:-1] if lines and lines[-1] == "" else lines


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
            [executable, "--version"], capture_output=True, text=True, timeout=timeout, check=False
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
