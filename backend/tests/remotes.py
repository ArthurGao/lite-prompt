"""Stand-ins for GitHub: bare repositories under a directory reached through a `file://` base
(LITE_PROMPT_GITHUB_BASE), so clone and fetch tests never touch the network (AGENTS.md rule 8)."""

import os
import subprocess
import time
from pathlib import Path

from lite_prompt.github import STAMP, GitHubSettings
from tests.repo_builder import RepoBuilder

SECRET = "ghp_FAKEsecretFAKEsecretFAKEsecret00"  # a made-up token


def clone_dir(tmp_path: Path, owner: str = "owner", repo: str = "lite-rag") -> Path:
    """Where `settings_for(tmp_path)` keeps the cache clone of owner/repo."""
    return tmp_path / "cache" / "repos" / "github.com" / owner / repo


def age(clone: Path, seconds: float) -> None:
    """Make the clone's last fetch look `seconds` old."""
    then = time.time() - seconds
    os.utime(clone / ".git" / STAMP, (then, then))


def bare_remote(base: Path, owner: str, repo: str, builder: RepoBuilder) -> Path:
    """A bare copy of `builder`'s repo at base/owner/repo.git that serves partial clones."""
    bare = base / owner / f"{repo}.git"
    bare.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "clone", "-q", "--bare", str(builder.root), str(bare)], check=True, timeout=30
    )
    subprocess.run(
        ["git", "-C", str(bare), "config", "uploadpack.allowFilter", "true"], check=True, timeout=30
    )
    return bare


def settings_for(tmp_path: Path, *, token: str = "") -> GitHubSettings:
    return GitHubSettings(
        cache_dir=tmp_path / "cache", base=f"file://{tmp_path / 'remotes'}", token=token
    )


def advance(builder: RepoBuilder, bare: Path, text: str, *, branch: str = "main") -> str:
    """Commit `text` as prompts/a.j2 on the current branch and push it as `branch`; the sha."""
    builder.write("prompts/a.j2", text)
    sha = builder.commit(f"set {text.strip()!r}")
    builder.git("push", "-q", str(bare), branch)
    return sha


def offline_git(clone: Path, *args: str) -> str:
    """stdout of a git call in `clone` that may not fetch a missing blob (GIT_NO_LAZY_FETCH)."""
    return subprocess.run(
        ["git", *args],
        cwd=clone,
        env=os.environ | {"GIT_NO_LAZY_FETCH": "1"},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout


def objects(clone: Path, kind: str) -> int:
    """How many objects of `kind` (blob, commit, ...) the clone holds locally."""
    out = offline_git(clone, "cat-file", "--batch-all-objects", "--batch-check=%(objecttype)")
    return out.split().count(kind)
