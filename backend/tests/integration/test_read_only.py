"""Read-only guarantee (design §8.6, §21, AGENTS.md rule 1): a full API walk, the draft routes
included, leaves `.git/` byte- and mtime-identical, and a repository-configured fsmonitor hook
never runs."""

import os
import stat
from pathlib import Path

from tests.api import BASE, TOKEN, open_api
from tests.scenarios import build_scenario


def tree_state(root: Path) -> dict[str, tuple[bytes, int]]:
    state: dict[str, tuple[bytes, int]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            path = Path(dirpath) / name
            info = path.lstat()
            content = path.read_bytes() if stat.S_ISREG(info.st_mode) else b""
            state[str(path.relative_to(root))] = (content, info.st_mtime_ns)
    return state


def test_full_walk_writes_nothing(tmp_path: Path) -> None:
    scenario = build_scenario(tmp_path / "repo")
    b = scenario.builder
    b.tag("v1.0", message="release")
    b.git("tag", "v0.9", scenario.shas["feature2"])  # off the main line, reachable
    marker = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "fsmonitor-hook"
    hook.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 1\n')
    hook.chmod(0o755)
    b.git("config", "core.fsmonitor", str(hook))
    b.write("prompts/answer.j2", "edited on disk\n")  # a working copy to read
    (b.root / "prompts/moved.md").unlink()
    before = tree_state(b.root / ".git")

    api = open_api(b.root)
    api.client.get("/api/repos").raise_for_status()
    at = api.sha()
    reads = 0
    for prompt in api.get("prompts", at=at)["prompts"]:
        for version in api.get("versions", at=at, path=prompt["path"])["versions"]:
            if version["kind"] == "deleted":
                continue
            api.get("content", at=at, path=version["path"], rev=version["rev"])
            reads += 1
    assert reads == 7 + 1 + 1 + 1  # answer (7 + WORKTREE), gone, moved (deleted row skipped)
    # the draft routes (design §21.3), on a version and on the working copy
    write = {"origin": BASE, "x-lite-prompt-token": TOKEN}
    draft = {"path": "prompts/answer.j2", "text": "Hi {{ name }}, a draft\n"}
    drafts = 0
    for rev in (scenario.shas["evil"], "WORKTREE"):
        known = {"path": "prompts/answer.j2", "rev": rev}
        for route, body in (
            ("diff", {"at": at, "left": known, "right": draft}),
            ("analyze", {"at": at, **draft}),
            ("patch", {"at": at, "base": known, **draft}),
            ("patch", {"at": at, "base": None, "path": "prompts/new.md", "text": "New\n"}),
        ):
            r = api.client.post(f"{api.base}/draft/{route}", json=body, headers=write)
            assert r.status_code == 200, (route, r.text)
            drafts += 1
    assert drafts == 8

    assert not marker.exists(), "the repository's fsmonitor hook ran"
    assert tree_state(b.root / ".git") == before
