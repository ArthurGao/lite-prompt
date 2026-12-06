"""The only module that runs git (backend AGENTS.md, design §8.6).

Every call is an argument list (never a shell) with a timeout, `--no-pager`, unquoted UTF-8 paths
and fsmonitor off, in an environment that takes no optional locks (no index refresh is written),
never prompts for credentials and allows only https transports. Lookups that can answer "absent"
are named methods, each knowing which exit code means absent.
"""

import os
import re
import subprocess
from pathlib import Path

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
MIN_VERSION = (2, 40)
ABSENT = 1  # the exit code of `rev-parse --verify -q`, `symbolic-ref -q`, `show-ref --verify -q`


def git_environment() -> dict[str, str]:
    """The environment every git call runs in (design §8.6)."""
    kept = {
        k: v
        for k, v in os.environ.items()
        if k not in LOCAL_ENV_VARS and not k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    }
    return kept | GIT_ENV


class Git:
    def __init__(self, cwd: Path, *, executable: str = "git", timeout: float = 10.0) -> None:
        self.cwd = cwd
        self.executable = executable
        self.timeout = timeout

    def _run(self, args: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                [self.executable, *PREFIX, *args],
                cwd=self.cwd,
                env=git_environment(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitMissing(f"git executable not found: {self.executable}") from exc
        except subprocess.TimeoutExpired as exc:
            raise GitTimeout(f"git {args[0]} timed out") from exc

    def _output(self, args: tuple[str, ...], *, absent_ok: bool) -> str | None:
        done = self._run(args)
        if done.returncode == 0:
            return done.stdout
        if absent_ok and done.returncode == ABSENT:
            return None
        raise GitError(f"git {args[0]} failed (exit {done.returncode})", done.stderr)

    def run(self, *args: str) -> str:
        """stdout of `git <args>`; GitError (with stderr) on a non-zero exit."""
        out = self._output(args, absent_ok=False)
        assert out is not None
        return out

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
