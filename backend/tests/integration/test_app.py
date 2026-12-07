from pathlib import Path

from lite_prompt import __version__
from lite_prompt.sources import Repos
from tests.api import client_for
from tests.fakes import failing_git
from tests.repo_builder import RepoBuilder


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


def test_bad_parameters_use_the_error_envelope(built: tuple[RepoBuilder, str]) -> None:
    """A missing or malformed query parameter is a 400 in the one error shape (design §12), not
    FastAPI's default 422 body; 422 stays reserved for not_text / too_large."""
    builder, _ = built
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    r = client_for(repos).get(f"/api/repos/{repo_id}/prompts")
    assert r.status_code == 400
    body = r.json()
    assert body["error"]["code"] == "bad_request"
    assert "at" in body["error"]["message"]
