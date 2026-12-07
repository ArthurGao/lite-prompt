import time
from pathlib import Path

import pytest

from lite_prompt import git as git_module
from lite_prompt.errors import GitError, GitMissing, GitTimeout
from lite_prompt.git import GIT_ENV, Git, ensure_git, hide_from_git
from tests.fakes import fake_git
from tests.repo_builder import RepoBuilder


def test_run_returns_stdout(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    assert Git(builder.root).run("rev-parse", "HEAD").strip() == sha


def test_env_is_applied(tmp_path: Path) -> None:
    assert GIT_ENV == {
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ALLOW_PROTOCOL": "https",
    }
    exe = fake_git(
        tmp_path,
        "envgit",
        'echo "argv=$*"; echo "locks=$GIT_OPTIONAL_LOCKS prompt=$GIT_TERMINAL_PROMPT '
        'proto=$GIT_ALLOW_PROTOCOL"',
    )
    out = Git(tmp_path, executable=exe).run("status")
    assert "argv=--no-pager -c core.quotepath=off -c core.fsmonitor=false status" in out
    assert "locks=0 prompt=0 proto=https" in out


def test_nonzero_exit_raises_with_stderr(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    with pytest.raises(GitError) as info:
        Git(builder.root).run("cat-file", "-p", "nope")
    assert "nope" in info.value.stderr


def test_lookups(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    git = Git(builder.root)
    assert git.resolve_commit("HEAD") == sha
    assert git.resolve_commit("main") == sha
    assert git.resolve_commit("nope") is None
    assert git.resolve_commit("--output=x") is None  # an option-looking ref is just a name
    assert git.current_branch() == "main"
    assert git.has_branch("main")
    assert not git.has_branch("nope")
    builder.checkout_detached(sha)
    assert git.current_branch() is None


def test_timeout(tmp_path: Path) -> None:
    exe = fake_git(tmp_path, "slowgit", "sleep 5")
    started = time.monotonic()
    with pytest.raises(GitTimeout):
        Git(tmp_path, executable=exe, timeout=0.2).run("x")
    assert time.monotonic() - started < 2


def test_missing_executable(tmp_path: Path) -> None:
    with pytest.raises(GitMissing):
        Git(tmp_path, executable=str(tmp_path / "no-git")).run("status")


def test_ensure_git_rejects_old(tmp_path: Path) -> None:
    old = fake_git(tmp_path, "oldgit", 'echo "git version 2.39.5"')
    with pytest.raises(GitMissing, match=r"2\.40"):
        ensure_git(old)
    new = fake_git(tmp_path, "newgit", 'echo "git version 2.55.0"')
    assert ensure_git(new) == (2, 55)


def test_ensure_git_missing(tmp_path: Path) -> None:
    with pytest.raises(GitMissing):
        ensure_git(str(tmp_path / "no-git"))


def test_lookups_raise_on_other_failures(tmp_path: Path) -> None:
    """Exit 1 is git's "not found" for these lookups; anything else (128: a broken repo, a
    missing object store) is a failure, not an answer."""
    git = Git(
        tmp_path, executable=fake_git(tmp_path, "brokengit", 'echo "fatal: boom" >&2; exit 128')
    )
    for lookup in (
        lambda: git.resolve_commit("HEAD"),
        git.current_branch,
        lambda: git.has_branch("x"),
    ):
        with pytest.raises(GitError) as info:
            lookup()
        assert info.value.stderr.strip() == "fatal: boom"


def test_repo_selecting_env_is_dropped(
    tmp_path: Path, built: tuple[RepoBuilder, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A GIT_DIR or injected config in the launching shell (a git hook, a script) must not
    redirect lite-prompt to another repository or change git's behaviour."""
    builder, sha = built
    other = RepoBuilder(tmp_path / "other")
    other.write("x.txt", "x\n")
    other.commit("other")
    monkeypatch.setenv("GIT_DIR", str(other.root / ".git"))
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "test.injected")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "yes")
    git = Git(builder.root)
    assert git.resolve_commit("HEAD") == sha
    with pytest.raises(GitError):  # `config --get` exits 1: the injected key is not there
        git.run("config", "--get", "test.injected")


def test_ensure_git_timeout(tmp_path: Path) -> None:
    started = time.monotonic()
    with pytest.raises(GitMissing, match="did not answer"):
        ensure_git(fake_git(tmp_path, "hunggit", "sleep 5"), timeout=0.2)
    assert time.monotonic() - started < 2


def test_secrets_are_not_inherited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A local repo's configured programs (clean filters) must never see lite-prompt's secrets."""
    monkeypatch.setenv("LITE_PROMPT_GITHUB_TOKEN", "tok-FAKE")
    monkeypatch.setenv("LITE_PROMPT_PROXY_SECRET", "proxy-FAKE")
    out = Git(tmp_path, executable=fake_git(tmp_path, "envgit", "env")).run("status")
    assert "LITE_PROMPT_" not in out
    assert "tok-FAKE" not in out and "proxy-FAKE" not in out


def test_no_lite_prompt_variable_is_inherited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nor the assistant's codes or a model key (design §20.3), nor any other LITE_PROMPT_
    variable: git needs none of them."""
    monkeypatch.setenv("LITE_PROMPT_ASSIST_CODES", "owner:codes-FAKE-0123456789")
    monkeypatch.setenv("LITE_PROMPT_GATEWAY_TOKEN", "gateway-FAKE")
    out = Git(tmp_path, executable=fake_git(tmp_path, "envgit", "env")).run("status")
    assert "codes-FAKE" not in out and "gateway-FAKE" not in out
    assert [line for line in out.splitlines() if line.startswith("LITE_PROMPT_")] == []


def test_a_variable_named_at_start_is_not_inherited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A model key under any name the deploy config gives it (`api_key_env`, design §20.3)
    never reaches git once the start names it; other variables still do."""
    monkeypatch.setattr(git_module, "_HIDDEN", frozenset())  # restored after the test
    monkeypatch.setenv("MY_GATEWAY_TOKEN", "gateway-FAKE")
    monkeypatch.setenv("MY_OTHER_SETTING", "kept-FAKE")
    hide_from_git(["MY_GATEWAY_TOKEN"])
    out = Git(tmp_path, executable=fake_git(tmp_path, "envgit", "env")).run("status")
    assert "gateway-FAKE" not in out and "MY_GATEWAY_TOKEN" not in out
    assert "MY_OTHER_SETTING=kept-FAKE" in out


def test_extra_env_is_added_last(tmp_path: Path) -> None:
    exe = fake_git(tmp_path, "envgit", 'echo "proto=$GIT_ALLOW_PROTOCOL extra=$EXTRA"')
    git = Git(tmp_path, executable=exe, env={"GIT_ALLOW_PROTOCOL": "https:file", "EXTRA": "x"})
    assert "proto=https:file extra=x" in git.run("status")


def test_read_blobs_in_one_batch(tmp_path: Path) -> None:
    """Many blobs from one `cat-file --batch` (design §8.2): bytes as stored, None for one over
    the limit or not a blob, each sha answered once however often it is asked."""
    b = RepoBuilder(tmp_path / "r")
    b.write("a.txt", "alpha\n")
    b.write("b.txt", "x" * 100)
    b.write("dir/c.bin", "\x00binary\n")
    sha = b.commit("first")
    git = Git(b.root)
    objects = {e.path: e.object for e in git.ls_tree(sha)}
    tree = git.run("rev-parse", f"{sha}:dir").strip()
    got = git.read_blobs([objects["a.txt"], objects["b.txt"], objects["dir/c.bin"], tree], 50)
    assert got == {
        objects["a.txt"]: b"alpha\n",
        objects["b.txt"]: None,  # 100 bytes, over the limit
        objects["dir/c.bin"]: b"\x00binary\n",
        tree: None,  # not a blob
    }
    assert git.read_blobs([objects["a.txt"]] * 3, 50) == {objects["a.txt"]: b"alpha\n"}
    assert git.read_blobs([], 50) == {}


def test_read_blobs_refuses_a_missing_object_and_a_non_sha(
    built: tuple[RepoBuilder, str],
) -> None:
    builder, _ = built
    git = Git(builder.root)
    with pytest.raises(GitError, match="missing"):
        git.read_blobs(["f" * 40], 100)
    with pytest.raises(ValueError, match="full object name"):
        git.read_blobs(["HEAD"], 100)


def test_read_blobs_times_out(tmp_path: Path) -> None:
    exe = fake_git(tmp_path, "slowgit", "sleep 5")
    started = time.monotonic()
    with pytest.raises(GitTimeout):
        Git(tmp_path, executable=exe, timeout=0.2).read_blobs(["a" * 40], 100)
    assert time.monotonic() - started < 2
