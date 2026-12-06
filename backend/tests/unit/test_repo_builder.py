"""The history operations every later stage's scripted repos are built from."""

import subprocess
from pathlib import Path

import pytest

from tests.repo_builder import RepoBuilder


def test_history_operations(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    body = "".join(f"line {i}\n" for i in range(10))
    b.write("p/a.txt", body)
    b.commit("add")
    b.rename("p/a.txt", "p/b.txt")
    b.write("p/b.txt", body + "one more\n")  # similar enough for -M to see a rename
    b.commit("rename + edit")
    b.chmod_x("p/b.txt")
    b.commit("mode only")
    b.branch("feat")
    b.write("p/b.txt", "v3\n")
    b.commit("on feat")
    b.tag("v-branch", message="annotated on feat")
    b.switch("main")
    merge = b.merge("feat", message="merge feat")
    b.tag("v1.0")
    b.rm("p/b.txt")
    b.commit("delete")
    names = b.git("log", "--first-parent", "--format=%s").split("\n")[:-1]
    assert names == ["delete", "merge feat", "mode only", "rename + edit", "add"]
    assert b.git("rev-parse", "v1.0^{commit}").strip() == merge
    assert b.git("cat-file", "-t", "v-branch").strip() == "tag"
    assert "R" in b.git("log", "-1", "-M", "--name-status", "--format=", "HEAD~3")


def test_merge_strategies(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("a.txt", "base\n")
    b.commit("base")
    b.branch("side")
    b.write("a.txt", "side change\n")
    b.commit("side")
    b.switch("main")
    b.merge("side", message="ours", strategy="ours")
    assert b.read("a.txt") == "base\n"
    b.branch("ev")
    b.write("other.txt", "x\n")
    b.commit("ev")
    b.switch("main")
    b.merge("ev", message="evil", edit={"a.txt": "neither parent\n"})
    assert b.git("show", "HEAD:a.txt") == "neither parent\n"


def test_commit_without_changes_fails_loudly(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("a.txt", "x\n")
    b.commit("first")
    with pytest.raises(subprocess.CalledProcessError) as info:
        b.commit("nothing changed")
    assert "nothing to commit" in (info.value.stdout + info.value.stderr)
    assert b.commit("empty on purpose", allow_empty=True)
