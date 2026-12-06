"""Scripted throwaway git repositories for tests (backend AGENTS.md rule 3).

Identity and dates come from the environment of each git call, never from `git config`, so commits
work with an empty global configuration (CI) and shas are deterministic.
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
        date = (EPOCH + timedelta(days=self._commits)).isoformat()
        env = os.environ | AUTHOR | {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        done = subprocess.run(
            ["git", *args], cwd=self.root, env=env, capture_output=True, text=True, check=True
        )
        return done.stdout

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        self._commits += 1
        return self.git("rev-parse", "HEAD").strip()

    def checkout_detached(self, sha: str) -> None:
        self.git("checkout", "-q", "--detach", sha)
