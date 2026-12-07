"""A patch from `make_patch` is one `git apply` accepts, for LF and CRLF files (design §21)."""

import subprocess
from pathlib import Path

import pytest

from lite_prompt.drafts import make_patch
from tests.repo_builder import RepoBuilder


def git_apply(root: Path, patch: str, *args: str) -> None:
    done = subprocess.run(
        ["git", "apply", *args, "-"],
        cwd=root,
        input=patch.encode(),
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_patch_applies(tmp_path: Path, eol: str) -> None:
    builder = RepoBuilder(tmp_path / "repo")
    base = f"alpha beta{eol}gamma{eol}delta{eol}"
    (builder.root / "p.txt").write_bytes(base.encode())
    (builder.root / "empty.txt").write_bytes(b"")
    builder.commit("base")
    edited = base.replace("beta", "BETA")

    for patch in (
        make_patch("p.txt", base, edited),
        make_patch("p.txt", base, base + f"more{eol}"),
        make_patch("q/new.txt", None, f"fresh{eol}"),
        make_patch("p.txt", base, "no newline at end"),
        make_patch("empty.txt", "", f"filled{eol}"),  # an empty base
        make_patch("p.txt", base, ""),  # every line removed
        make_patch("q/blank.txt", None, ""),  # a new, empty file
    ):
        git_apply(builder.root, patch, "--check")


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_patch_applied_gives_the_draft_bytes(tmp_path: Path, eol: str) -> None:
    builder = RepoBuilder(tmp_path / "repo")
    base = f"one{eol}two{eol}three{eol}"
    (builder.root / "p.txt").write_bytes(base.encode())
    builder.commit("base")
    draft = f"one{eol}TWO{eol}three{eol}four"

    git_apply(builder.root, make_patch("p.txt", base, draft))
    assert (builder.root / "p.txt").read_bytes() == draft.encode()
