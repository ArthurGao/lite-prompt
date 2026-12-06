from pathlib import Path

from fastapi.testclient import TestClient

from lite_prompt import __version__
from lite_prompt.server.app import create_app
from lite_prompt.sources import Repos
from tests.fakes import failing_git
from tests.repo_builder import RepoBuilder

BASE = "http://127.0.0.1:8780"


def client_for(repos: Repos, static_dir: Path | None = None) -> TestClient:
    app = create_app(repos, token="tok", static_dir=static_dir, origins={BASE})
    return TestClient(app, base_url=BASE)


def test_health() -> None:
    r = client_for(Repos()).get("/api/health")
    assert r.json() == {"status": "ok", "version": __version__}


def test_list_and_get(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    client = client_for(repos)
    listed = client.get("/api/repos").json()
    assert [(r["repo_id"], r["sha"], r["name"]) for r in listed] == [(repo_id, sha, "lite-rag")]
    detail = client.get(f"/api/repos/{repo_id}").json()
    assert detail["source"] == str(builder.root.resolve())
    assert detail["branch"] == "main"


def test_unknown_repo() -> None:
    r = client_for(Repos()).get("/api/repos/0000000000000000")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_unknown_api_path() -> None:
    r = client_for(Repos()).get("/api/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_git_failure_is_json(tmp_path: Path, built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    repos = Repos(git_executable=failing_git(tmp_path, "fatal: boom"))
    repo_id = repos.open_local(builder.root).repo_id
    (tmp_path / "fail").touch()
    r = client_for(repos).get(f"/api/repos/{repo_id}")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "git_error", "message": "fatal: boom"}}


def test_git_failure_redacts_credentials(tmp_path: Path, built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    leak = "fatal: unable to access 'https://user:s3cret@github.com/x/y.git/'"
    repos = Repos(git_executable=failing_git(tmp_path, leak))
    repo_id = repos.open_local(builder.root).repo_id
    (tmp_path / "fail").touch()
    message = client_for(repos).get(f"/api/repos/{repo_id}").json()["error"]["message"]
    assert "s3cret" not in message
    assert "github.com/x/y.git" in message


def test_page_carries_token(static: Path) -> None:
    r = client_for(Repos(), static).get("/")
    assert r.status_code == 200
    assert '<meta name="lite-prompt-token" content="tok">' in r.text
    assert r.headers["cache-control"] == "no-store"


def test_no_frontend_build() -> None:
    client = client_for(Repos(), None)
    r = client.get("/")
    assert r.status_code == 503
    assert "scripts/build_frontend.py" in r.text
    assert client.get("/api/health").status_code == 200


def test_history_routes_are_declared_but_not_built(built: tuple[RepoBuilder, str]) -> None:
    """Contracts first (P1-P3 tracks replace each stub): the routes exist with their parameters and
    answer 501 in the error envelope until their stage lands."""
    builder, sha = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    client = client_for(repos)
    base = f"/api/repos/{repo_id}"
    for url in (
        f"{base}/prompts?at={sha}",
        f"{base}/versions?at={sha}&path=prompts/a.j2",
        f"{base}/content?at={sha}&path=prompts/a.j2&rev={sha}",
        f"{base}/diff?at={sha}&left_path=prompts/a.j2&left_rev={sha}"
        f"&right_path=prompts/a.j2&right_rev={sha}",
    ):
        r = client.get(url)
        assert r.status_code == 501, url
        assert r.json()["error"]["code"] == "not_implemented"
