"""GitHub sources (design §6, §13, §17.3): parsing, cache clones, fetch, credentials.

A source is parsed strictly and lower-cased; lite-prompt builds the clone URL itself, so the
user's text never reaches git as a URL. Cache clones are partial (`--filter=blob:none`) and never
checked out. One clone or fetch runs per repo at a time (an `flock` on a file next to the clone,
which holds across threads and processes). A token, when configured, reaches git only through a
credential helper that reads it from the environment of the git call: never a URL, an argument,
`.git/config` or a log. Clone / fetch failures surface as fixed messages (§12); git's own output
goes to the log only, redacted.
"""

import fcntl
import logging
import os
import re
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from lite_prompt.errors import FetchFailed, GitError, SourceError
from lite_prompt.git import Git
from lite_prompt.redact import redact

log = logging.getLogger("lite_prompt.github")

GITHUB = "https://github.com"
PREFIX = GITHUB + "/"
_SOURCE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
NETWORK_TIMEOUT = 300.0  # clone and fetch (design §8.6)
STAMP = "lite-prompt-fetched"  # in the clone's .git: touched after each clone / fetch that worked
# A shell function git runs for `credential.helper`; it prints the token only for `get`, reading
# it from the environment, so the token is never part of any argument or config value.
HELPER = (
    '!f() { test "$1" = get || return 0; '
    "printf 'username=x-access-token\\npassword=%s\\n' \"$LITE_PROMPT_GITHUB_TOKEN\"; }; f"
)


@dataclass(frozen=True)
class GitHubSource:
    owner: str  # lower-cased
    repo: str  # lower-cased, without .git

    @property
    def canonical(self) -> str:
        return f"github.com/{self.owner}/{self.repo}"


def _strip(text: str) -> str:
    if text[: len(PREFIX)].lower() == PREFIX:
        text = text[len(PREFIX) :]
    if text.lower().endswith(".git"):
        text = text[:-4]
    return text


def parse_source(text: str) -> GitHubSource:
    """`owner/repo` or `https://github.com/owner/repo[.git]`, else SourceError (design §6)."""
    body = _strip(text)
    if _SOURCE.fullmatch(body) is None:
        raise SourceError(f"not a GitHub source (owner/repo): {text!r}")
    owner, repo = body.lower().split("/")
    if repo in (".", ".."):
        raise SourceError(f"not a GitHub source (owner/repo): {text!r}")
    return GitHubSource(owner, repo)


def looks_like_github(text: str) -> bool:
    try:
        parse_source(text)
    except SourceError:
        return False
    return True


def check_ref(ref: str) -> str:
    """A configured ref is a plain branch or tag name (a remote branch first, then a tag)."""
    if (
        _REF.fullmatch(ref) is None
        or ".." in ref
        or "//" in ref
        or ref.endswith(("/", ".lock", "."))
    ):
        raise SourceError(f"not a branch or tag name: {ref!r}")
    return ref


def cache_root() -> Path:
    """lite-prompt's cache root: `LITE_PROMPT_CACHE_DIR`, or ~/.cache/lite-prompt."""
    return Path(os.environ.get("LITE_PROMPT_CACHE_DIR") or Path.home() / ".cache" / "lite-prompt")


@dataclass(frozen=True)
class GitHubSettings:
    """Read from the environment at start, never from a request (design §13.3).

    `base` is `LITE_PROMPT_GITHUB_BASE` (tests: a `file://` directory of bare repos), which also
    widens the allowed transports to `file`; `token` is `LITE_PROMPT_GITHUB_TOKEN`."""

    cache_dir: Path
    base: str = GITHUB
    token: str = field(default="", repr=False)

    @classmethod
    def from_env(cls) -> "GitHubSettings":
        base = os.environ.get("LITE_PROMPT_GITHUB_BASE") or GITHUB
        return cls(
            cache_dir=cache_root(),
            base=base.rstrip("/"),
            token=os.environ.get("LITE_PROMPT_GITHUB_TOKEN", ""),
        )

    @property
    def root(self) -> Path:
        return self.cache_dir / "repos" / "github.com"

    def clone_url(self, source: GitHubSource) -> str:
        return f"{self.base}/{source.owner}/{source.repo}.git"

    def env(self) -> dict[str, str]:
        """Added to every git call in a cache clone (reads too: a partial clone fetches blobs
        on demand, with the same transports and credentials)."""
        env = {"GIT_ALLOW_PROTOCOL": "https" if self.base == GITHUB else "https:file"}
        if self.token:
            env |= {
                "LITE_PROMPT_GITHUB_TOKEN": self.token,
                "GIT_CONFIG_COUNT": "2",
                "GIT_CONFIG_KEY_0": "credential.helper",
                "GIT_CONFIG_VALUE_0": "",  # drop helpers from the user's config for this call
                "GIT_CONFIG_KEY_1": "credential.helper",
                "GIT_CONFIG_VALUE_1": HELPER,
            }
        return env

    def mask(self, text: str) -> str:
        """Redacted, and the token's own value masked wherever git printed it."""
        text = redact(text)
        return text.replace(self.token, "***") if self.token else text


def cache_path(settings: GitHubSettings, source: GitHubSource) -> Path:
    """The cache clone's directory; refused unless it resolves to exactly root/owner/repo."""
    root = settings.root.resolve()
    path = (root / source.owner / source.repo).resolve()
    if path != root / source.owner / source.repo:
        raise SourceError(f"the cache directory for {source.canonical} is outside the cache root")
    return path


def fetch_error_message(stderr: str) -> str:
    """The fixed message the API shows for a failed clone or fetch (design §12)."""
    text = stderr.lower()
    if "authentication failed" in text or "invalid username or" in text or " 403" in text:
        return "authentication failed"
    if (
        "not found" in text
        or "could not read username" in text
        or "does not appear to be a git repository" in text
    ):
        return "repository not found or no access"
    if any(
        s in text
        for s in (
            "could not resolve host",
            "failed to connect",
            "couldn't connect",
            "network is unreachable",
            "connection timed out",
            "connection refused",
        )
    ):
        return "network unreachable"
    return "fetch failed"


@contextmanager
def repo_lock(path: Path) -> Iterator[None]:
    """Exclusive while one clone or fetch of `path` runs (threads and processes alike)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.parent / f".{path.name}.lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def last_fetch(path: Path) -> float | None:
    """Wall-clock time of the last clone or fetch that worked, or None."""
    try:
        return (path / ".git" / STAMP).stat().st_mtime
    except FileNotFoundError:
        return None


def _stamp(path: Path) -> None:
    (path / ".git" / STAMP).touch()


def _network_git(settings: GitHubSettings, cwd: Path, executable: str) -> Git:
    # LC_ALL=C: the error mapping reads git's English messages
    env = settings.env() | {"LC_ALL": "C", "LANGUAGE": ""}
    return Git(cwd, executable=executable, timeout=NETWORK_TIMEOUT, env=env)


def _network(settings: GitHubSettings, source: GitHubSource, git: Git, *args: str) -> None:
    try:
        git.run(*args)
    except GitError as exc:
        if exc.status != 500:  # a timeout keeps its own status (504)
            raise
        log.warning("git %s of %s failed: %s", args[0], source.canonical, settings.mask(exc.stderr))
        raise FetchFailed(fetch_error_message(exc.stderr)) from None


def clone(settings: GitHubSettings, source: GitHubSource, path: Path, *, executable: str) -> bool:
    """Clone into `path` unless it exists (another caller may have cloned it while this one
    waited for the lock); True when this call cloned. A partial clone lands in a temporary
    directory first, so `path` only ever holds a complete clone."""
    with repo_lock(path):
        if path.exists():
            return False
        partial = path.parent / f".{path.name}.partial"
        shutil.rmtree(partial, ignore_errors=True)
        git = _network_git(settings, path.parent, executable)
        try:
            _network(
                settings,
                source,
                git,
                "clone",
                "--quiet",
                "--filter=blob:none",
                "--no-checkout",
                "--",
                settings.clone_url(source),
                str(partial),
            )
            _stamp(partial)
            partial.rename(path)
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        log.info("cloned %s", source.canonical)
        return True


def fetch(
    settings: GitHubSettings,
    source: GitHubSource,
    path: Path,
    *,
    executable: str,
    min_age: float = 0.0,
) -> bool:
    """`fetch --prune origin` + `remote set-head origin --auto`, unless the last one that worked
    is younger than `min_age` seconds (checked under the lock, so a waiter does not repeat the
    fetch it waited for); True when this call fetched."""
    with repo_lock(path):
        fetched = last_fetch(path)
        if fetched is not None and time.time() - fetched < min_age:
            return False
        git = _network_git(settings, path, executable)
        _network(settings, source, git, "fetch", "--quiet", "--prune", "origin")
        _network(settings, source, git, "remote", "set-head", "origin", "--auto")
        _stamp(path)
        log.info("fetched %s", source.canonical)
        return True
