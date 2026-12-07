"""The viewer's API in tests: one app per Repos, a TestClient on the viewer's own origin."""

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from lite_prompt.assistant import Assistant
from lite_prompt.code.identity import Scanner
from lite_prompt.review import Reviewer
from lite_prompt.server.app import create_app
from lite_prompt.sources import Repos

BASE = "http://127.0.0.1:8780"
TOKEN = "tok"


def client_for(
    repos: Repos,
    static_dir: Path | None = None,
    scanner: Scanner | None = None,
    reviewer: Reviewer | None = None,
    assistant: Assistant | None = None,
) -> TestClient:
    app = create_app(
        repos,
        token=TOKEN,
        static_dir=static_dir,
        origins={BASE},
        scanner=scanner,
        reviewer=reviewer,
        assistant=assistant,
    )
    return TestClient(app, base_url=BASE)


class Api:
    def __init__(
        self,
        repos: Repos,
        repo_id: str,
        scanner: Scanner | None = None,
        reviewer: Reviewer | None = None,
        assistant: Assistant | None = None,
    ) -> None:
        self.client = client_for(repos, scanner=scanner, reviewer=reviewer, assistant=assistant)
        self.repo_id = repo_id
        self.base = f"/api/repos/{repo_id}"

    def get(self, endpoint: str, **params: str) -> Any:
        r = self.client.get(f"{self.base}/{endpoint}", params=params)
        assert r.status_code == 200, r.text
        return r.json()

    def status(self, endpoint: str, **params: str) -> tuple[int, str]:
        r = self.client.get(f"{self.base}/{endpoint}", params=params)
        return r.status_code, r.json()["error"]["code"] if r.status_code != 200 else "ok"

    def sha(self) -> str:
        r = self.client.get(self.base)
        assert r.status_code == 200
        sha: str = r.json()["sha"]
        return sha


def open_api(
    root: Path,
    git_executable: str = "git",
    ref: str = "HEAD",
    scanner: Scanner | None = None,
    reviewer: Reviewer | None = None,
    assistant: Assistant | None = None,
) -> Api:
    repos = Repos(git_executable=git_executable)
    return Api(repos, repos.open_local(root, ref).repo_id, scanner, reviewer, assistant)
