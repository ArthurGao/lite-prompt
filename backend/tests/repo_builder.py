"""Scripted throwaway git repositories for tests (backend AGENTS.md rule 3).

Identity and dates come from the environment of each git call, never from `git config`, so commits
work with an empty global configuration (CI) and shas are deterministic. Every operation is one git
call that raises `CalledProcessError` (with git's output) when git refuses.
"""

import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

AUTHOR = {
    "GIT_AUTHOR_NAME": "Prompt Tester",
    "GIT_AUTHOR_EMAIL": "tester@example.invalid",
    "GIT_COMMITTER_NAME": "Prompt Tester",
    "GIT_COMMITTER_EMAIL": "tester@example.invalid",
}
EPOCH = datetime(2026, 1, 1, tzinfo=UTC)


class RepoBuilder:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._commits = 0
        root.mkdir(parents=True, exist_ok=True)
        # explicit -b: CI's git has no init.defaultBranch
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        """stdout of one git call at the next commit's fixed date."""
        date = (EPOCH + timedelta(days=self._commits)).isoformat()
        env = os.environ | AUTHOR | {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        done = subprocess.run(
            ["git", *args], cwd=self.root, env=env, capture_output=True, text=True, check=False
        )
        if done.returncode != 0:
            raise subprocess.CalledProcessError(
                done.returncode, ["git", *args], done.stdout, done.stderr
            )
        return done.stdout

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def read(self, path: str) -> str:
        return (self.root / path).read_text(encoding="utf-8")

    def _done(self) -> str:
        self._commits += 1
        return self.git("rev-parse", "HEAD").strip()

    def commit(self, message: str, *, allow_empty: bool = False) -> str:
        """Stage everything and commit; fails when nothing changed unless `allow_empty`."""
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message, *(["--allow-empty"] if allow_empty else []))
        return self._done()

    def rename(self, old: str, new: str) -> None:
        (self.root / new).parent.mkdir(parents=True, exist_ok=True)
        self.git("mv", old, new)

    def rm(self, path: str) -> None:
        self.git("rm", "-q", path)

    def chmod_x(self, path: str) -> None:
        target = self.root / path
        target.chmod(target.stat().st_mode | 0o111)

    def branch(self, name: str) -> None:
        """Create `name` at HEAD and switch to it."""
        self.git("switch", "-q", "-c", name)

    def switch(self, name: str) -> None:
        self.git("switch", "-q", name)

    def merge(
        self,
        name: str,
        *,
        message: str,
        strategy: str | None = None,
        edit: dict[str, str] | None = None,
    ) -> str:
        """A merge commit (`--no-ff`) of `name` into HEAD. `strategy="ours"` keeps HEAD's tree;
        `edit` writes files before committing the merge (an "evil merge")."""
        args = ["merge", "-q", "--no-ff", "--no-commit", *(["-s", strategy] if strategy else [])]
        self.git(*args, name)
        for path, text in (edit or {}).items():
            self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self._done()

    def tag(self, name: str, *, message: str | None = None) -> None:
        """A lightweight tag, or an annotated one when `message` is given, at HEAD."""
        self.git("tag", *(["-a", "-m", message] if message else []), name)

    def checkout_detached(self, sha: str) -> None:
        self.git("checkout", "-q", "--detach", sha)
