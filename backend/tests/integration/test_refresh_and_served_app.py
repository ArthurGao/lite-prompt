"""`POST /api/repos/{id}/refresh` and the app in served mode (design §12, §17)."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from lite_prompt.server.app import create_app
from lite_prompt.server.guard import Served
from lite_prompt.sources import Repos
from tests.api import BASE, client_for
from tests.fakes import fake_git
from tests.remotes import SECRET, advance, age, clone_dir, settings_for
from tests.repo_builder import RepoBuilder

WRITE = {"origin": BASE, "x-lite-prompt-token": "tok"}
PUBLIC = "https://prompts.example.org"
PROXY = "p" * 40
PROXIED = {"host": "prompts.example.org", "x-lite-prompt-proxy": PROXY}


def served_client(repos: Repos, static_dir: Path | None = None) -> TestClient:
    app = create_app(
        repos, token="tok", static_dir=static_dir, origins=set(), served=Served(PUBLIC, PROXY)
    )
    return TestClient(app, base_url=PUBLIC)


def test_refresh_local_repo(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    builder.write("prompts/a.j2", "Hi\n")
    second = builder.commit("second")
    r = client_for(repos).post(f"/api/repos/{repo_id}/refresh", headers=WRITE)
    assert r.status_code == 200
    assert r.json()["sha"] == second


def test_refresh_needs_the_token(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    r = client_for(repos).post(f"/api/repos/{repo_id}/refresh", headers={"origin": BASE})
    assert r.status_code == 403


def test_refresh_unknown_repo() -> None:
    r = client_for(Repos()).post("/api/repos/0000000000000000/refresh", headers=WRITE)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_refresh_github_fetches(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    builder, bare = remote
    repos = Repos(github=settings_for(tmp_path))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    second = advance(builder, bare, "Hi\n")
    age(clone_dir(tmp_path), 61)
    r = client_for(repos).post(f"/api/repos/{repo_id}/refresh", headers=WRITE)
    assert r.status_code == 200
    assert (r.json()["sha"], r.json()["kind"]) == (second, "github")


def test_refresh_failure_is_a_mapped_502_without_the_secret(
    tmp_path: Path, remote: object, caplog: pytest.LogCaptureFixture
) -> None:
    # the real git, until `fail` exists; then every fetch prints a credential and fails
    leak = f"fatal: Authentication failed for 'https://x:{SECRET}@github.com/'\\npassword={SECRET}"
    exe = fake_git(
        tmp_path,
        "leakgit",
        f'if [ -e "{tmp_path}/fail" ]; then printf "{leak}\\n" >&2; exit 128; fi\nexec git "$@"',
    )
    repos = Repos(git_executable=exe, github=settings_for(tmp_path, token=SECRET))
    repo_id = repos.open_github("owner/lite-rag").repo_id
    (tmp_path / "fail").touch()
    age(clone_dir(tmp_path), 61)
    with caplog.at_level(logging.DEBUG):
        r = client_for(repos).post(f"/api/repos/{repo_id}/refresh", headers=WRITE)
    assert r.status_code == 502
    assert r.json() == {"error": {"code": "fetch_failed", "message": "authentication failed"}}
    assert "Authentication failed" in caplog.text
    assert SECRET not in caplog.text and SECRET not in r.text


def test_served_lists_configured_repos(built: tuple[RepoBuilder, str], static: Path) -> None:
    builder, sha = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    client = served_client(repos, static)
    listed = client.get("/api/repos", headers=PROXIED).json()
    assert [(r["repo_id"], r["sha"]) for r in listed] == [(repo_id, sha)]
    page = client.get("/", headers=PROXIED)
    assert page.status_code == 200 and 'name="lite-prompt-token"' in page.text


def test_served_without_the_proxy_secret_answers_nothing(
    built: tuple[RepoBuilder, str], static: Path
) -> None:
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    client = served_client(repos, static)
    for path in ("/", "/api/repos", f"/api/repos/{repo_id}", "/api/health"):
        r = client.get(path, headers={"host": "prompts.example.org"})
        assert r.status_code == 403, path
        assert "lite-prompt-token" not in r.text


def test_served_refuses_opening_repos() -> None:
    """`POST /api/repos` does not exist in served mode: 405 even with the page's token."""
    headers = {**PROXIED, "origin": PUBLIC, "x-lite-prompt-token": "tok"}
    r = served_client(Repos()).post("/api/repos", headers=headers, json={"source": "/etc"})
    assert r.status_code == 405


def test_served_refresh(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    headers = {**PROXIED, "origin": PUBLIC, "x-lite-prompt-token": "tok"}
    r = served_client(repos).post(f"/api/repos/{repo_id}/refresh", headers=headers)
    assert r.status_code == 200 and r.json()["sha"] == sha


def test_local_info_offers_github_and_local_paths() -> None:
    r = client_for(Repos()).get("/api/info")
    assert r.json() == {
        "mode": "local",
        "can_open": True,
        "open_kinds": ["github", "local"],
        "limits": None,
        "assist": None,  # P9: no [assist] (design §20.4)
    }


def test_served_info_without_open_offers_nothing() -> None:
    r = served_client(Repos()).get("/api/info", headers=PROXIED)
    assert (r.json()["mode"], r.json()["can_open"]) == ("served", False)


def test_local_mode_opens_a_path_from_the_page(built: tuple[RepoBuilder, str]) -> None:
    """Design §6 / §19.1: the home page's open box; the repo is ready when the call returns."""
    builder, sha = built
    repos = Repos()
    client = client_for(repos)
    r = client.post("/api/repos", headers=WRITE, json={"source": str(builder.root)})
    assert r.status_code == 200, r.text
    assert (r.json()["kind"], r.json()["sha"], r.json()["pinned"]) == ("local", sha, True)
    assert [s["repo_id"] for s in client.get("/api/repos").json()] == [r.json()["repo_id"]]


def test_opening_needs_the_token(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    r = client_for(Repos()).post(
        "/api/repos", headers={"origin": BASE}, json={"source": str(builder.root)}
    )
    assert r.status_code == 403
