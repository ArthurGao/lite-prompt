import os
import subprocess
from pathlib import Path

import pytest

from lite_prompt.errors import SourceError
from lite_prompt.github import (
    GitHubSettings,
    cache_path,
    check_ref,
    fetch_error_message,
    looks_like_github,
    parse_source,
)
from tests.remotes import SECRET


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("owner/repo", "github.com/owner/repo"),
        ("ArthurGao/Lite-Rag", "github.com/arthurgao/lite-rag"),
        ("arthurgao/lite-rag", "github.com/arthurgao/lite-rag"),
        ("owner/repo.git", "github.com/owner/repo"),
        ("https://github.com/owner/repo", "github.com/owner/repo"),
        ("https://github.com/Owner/Repo.git", "github.com/owner/repo"),
        ("a/r.x_y-z", "github.com/a/r.x_y-z"),
        ("o-1/...", "github.com/o-1/..."),
        ("a" * 39 + "/r", f"github.com/{'a' * 39}/r"),
        ("o/" + "r" * 100, f"github.com/o/{'r' * 100}"),
    ],
)
def test_accepted_sources(text: str, canonical: str) -> None:
    source = parse_source(text)
    assert source.canonical == canonical
    assert f"github.com/{source.owner}/{source.repo}" == canonical


@pytest.mark.parametrize(
    "text",
    [
        "owner/..",
        "owner/.",
        "owner/../x",
        "../x",
        "./x",
        "owner/.git",
        "ext::sh -c touch% /tmp/pwned",
        "-uowner/repo",
        "-owner/repo",
        "owner",
        "owner/repo/extra",
        "owner/repo\n",
        "owner/repo ",
        " owner/repo",
        "owner/re po",
        "owner/repo?x=1",
        "git@github.com:owner/repo",
        "file:///tmp/owner/repo",
        "http://github.com/owner/repo",
        "https://evil.example/owner/repo",
        "https://github.com.evil.example/owner/repo",
        "https://user:pw@github.com/owner/repo",
        "a" * 40 + "/r",
        "o/" + "r" * 101,
        "",
        "owner_x/repo",
    ],
)
def test_rejected_sources(text: str) -> None:
    with pytest.raises(SourceError):
        parse_source(text)


def test_looks_like_github() -> None:
    assert looks_like_github("owner/repo")
    assert looks_like_github("https://github.com/owner/repo")
    assert not looks_like_github("/abs/path")
    assert not looks_like_github("../x")
    assert not looks_like_github("owner/..")


def test_cache_path_stays_under_root(tmp_path: Path) -> None:
    settings = GitHubSettings(cache_dir=tmp_path / "cache")
    path = cache_path(settings, parse_source("Owner/Repo"))
    assert path == (tmp_path / "cache" / "repos" / "github.com" / "owner" / "repo").resolve()


def test_cache_path_refuses_a_symlinked_owner(tmp_path: Path) -> None:
    settings = GitHubSettings(cache_dir=tmp_path / "cache")
    root = tmp_path / "cache" / "repos" / "github.com"
    root.mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    (root / "owner").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(SourceError, match="outside the cache"):
        cache_path(settings, parse_source("owner/repo"))


@pytest.mark.parametrize("ref", ["main", "release/1.x", "v1.2.3", "HEAD"])
def test_check_ref_accepts(ref: str) -> None:
    assert check_ref(ref) == ref


@pytest.mark.parametrize("ref", ["-u", "a..b", "x@{1}", "", "a b", "../x", "/main", "main/"])
def test_check_ref_rejects(ref: str) -> None:
    with pytest.raises(SourceError):
        check_ref(ref)


@pytest.mark.parametrize(
    ("stderr", "message"),
    [
        (
            "remote: Repository not found.\nfatal: repository 'x' not found",
            "repository not found or no access",
        ),
        (
            "fatal: could not read Username for 'https://github.com': terminal prompts disabled",
            "repository not found or no access",
        ),
        ("fatal: Authentication failed for 'https://github.com/o/r.git/'", "authentication failed"),
        (
            "remote: Invalid username or token.\nfatal: Authentication failed",
            "authentication failed",
        ),
        (
            "fatal: unable to access 'https://github.com/o/r/': Could not resolve host: github.com",
            "network unreachable",
        ),
        (
            "fatal: unable to access 'x': Failed to connect to github.com port 443",
            "network unreachable",
        ),
        ("fatal: something else entirely", "fetch failed"),
        ("", "fetch failed"),
    ],
)
def test_fetch_error_messages(stderr: str, message: str) -> None:
    assert fetch_error_message(stderr) == message


def test_settings_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LITE_PROMPT_GITHUB_BASE", raising=False)
    monkeypatch.delenv("LITE_PROMPT_CACHE_DIR", raising=False)
    monkeypatch.delenv("LITE_PROMPT_GITHUB_TOKEN", raising=False)
    settings = GitHubSettings.from_env()
    assert settings.base == "https://github.com"
    assert settings.cache_dir == Path.home() / ".cache" / "lite-prompt"
    assert settings.env()["GIT_ALLOW_PROTOCOL"] == "https"
    assert "GIT_CONFIG_COUNT" not in settings.env()  # no token, no helper


def test_test_base_allows_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITE_PROMPT_GITHUB_BASE", f"file://{tmp_path}/remotes/")
    monkeypatch.setenv("LITE_PROMPT_CACHE_DIR", str(tmp_path / "c"))
    settings = GitHubSettings.from_env()
    assert settings.base == f"file://{tmp_path}/remotes"
    assert settings.cache_dir == tmp_path / "c"
    assert settings.env()["GIT_ALLOW_PROTOCOL"] == "https:file"
    assert (
        settings.clone_url(parse_source("Owner/Repo"))
        == f"file://{tmp_path}/remotes/owner/repo.git"
    )


def test_clone_url_is_built_not_passed_through() -> None:
    settings = GitHubSettings(cache_dir=Path("/x"))
    url = settings.clone_url(parse_source("https://github.com/Owner/Repo.git"))
    assert url == "https://github.com/owner/repo.git"


def test_credential_helper_reads_the_token_from_the_environment(tmp_path: Path) -> None:
    """The helper is configured through the environment; it prints the token only when git asks,
    and the token itself is in neither the helper's text nor any argument."""
    secret = SECRET
    settings = GitHubSettings(cache_dir=tmp_path, token=secret)
    env = settings.env()
    assert secret not in "".join(v for k, v in env.items() if k != "LITE_PROMPT_GITHUB_TOKEN")
    assert env["LITE_PROMPT_GITHUB_TOKEN"] == secret
    done = subprocess.run(
        ["git", "credential", "fill"],
        input="protocol=https\nhost=github.com\n\n",
        env=os.environ | env,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert f"password={secret}" in done.stdout.splitlines()
    assert "username=x-access-token" in done.stdout.splitlines()
