"""Executables standing in for git: the subprocess boundary, the one place tests fake."""

import stat
from pathlib import Path


def fake_git(tmp_path: Path, name: str, body: str) -> str:
    """A `#!/bin/sh` script at tmp_path/name running `body`; returns its path."""
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def recording_git(tmp_path: Path, before: str = "") -> tuple[str, Path]:
    """Runs the shell snippet `before`, then the real git, appending each call's arguments (one
    line per call) to the returned log: how tests prove what reached git, or that nothing did."""
    log = tmp_path / "git-calls.log"
    log.touch()
    return fake_git(tmp_path, "recgit", f'echo "$*" >> "{log}"\n{before}\nexec git "$@"'), log


def failing_git(tmp_path: Path, stderr: str) -> str:
    """Runs the real git until tmp_path/fail exists, then prints `stderr` and exits 128."""
    return fake_git(
        tmp_path,
        "wrapgit",
        f'if [ -e "{tmp_path}/fail" ]; then echo "{stderr}" >&2; exit 128; fi\nexec git "$@"',
    )
