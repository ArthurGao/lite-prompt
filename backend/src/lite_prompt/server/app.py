"""The viewer's HTTP API (design §12) and the built single-page app with this process's token."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from lite_prompt import __version__
from lite_prompt.contracts import (
    Content,
    Diff,
    Health,
    PromptList,
    RepoDetail,
    RepoSummary,
    VersionList,
)
from lite_prompt.errors import LitePromptError, NotImplementedYet
from lite_prompt.server.guard import Guard, error_body
from lite_prompt.sources import Repos

NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>lite-prompt</title>
<p>The viewer's page is not built. From <code>backend/</code> run
<code>uv run python scripts/build_frontend.py</code>; the API under <code>/api</code> works
without it.</p>"""


def _error(status: int, message: str, code: str) -> Response:
    return Response(error_body(message, code), status_code=status, media_type="application/json")


def create_app(repos: Repos, *, token: str, static_dir: Path | None, origins: set[str]) -> FastAPI:
    app = FastAPI(
        title="lite-prompt",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        # operationId = the route function's name, so the generated client reads listRepos()
        generate_unique_id_function=lambda route: route.name,
    )
    app.add_middleware(Guard, origins=origins, token=token)

    @app.exception_handler(LitePromptError)
    async def _lite_prompt_error(_: Request, exc: LitePromptError) -> Response:
        return _error(exc.status, exc.public(), exc.code)

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(status="ok", version=__version__)

    @app.get("/api/repos", response_model=list[RepoSummary])
    def listRepos() -> list[RepoSummary]:  # the operationId the client uses
        return repos.list()

    @app.get("/api/repos/{repo_id}", response_model=RepoDetail)
    def getRepo(repo_id: str) -> RepoDetail:
        return repos.get(repo_id)

    # History routes (design §12). `at` is a snapshot sha this process resolved; `path` / `rev` are
    # checked against the allow-list (§13) before any git call. Stubs until P1 / P3 land.
    @app.get("/api/repos/{repo_id}/prompts", response_model=PromptList)
    def listPrompts(repo_id: str, at: str) -> PromptList:
        raise NotImplementedYet("listing prompts lands in P1")

    @app.get("/api/repos/{repo_id}/versions", response_model=VersionList)
    def listVersions(repo_id: str, at: str, path: str) -> VersionList:
        raise NotImplementedYet("version history lands in P1")

    @app.get("/api/repos/{repo_id}/content", response_model=Content)
    def getContent(repo_id: str, at: str, path: str, rev: str) -> Content:
        raise NotImplementedYet("reading a version lands in P1")

    @app.get("/api/repos/{repo_id}/diff", response_model=Diff)
    def getDiff(
        repo_id: str,
        at: str,
        left_path: str,
        left_rev: str,
        right_path: str,
        right_rev: str,
        context: int = 3,
    ) -> Diff:
        raise NotImplementedYet("diff lands in P3")

    index = static_dir / "index.html" if static_dir else None

    @app.get("/", include_in_schema=False)
    def page() -> Response:
        if index is None or not index.is_file():
            return HTMLResponse(NO_FRONTEND, status_code=503)
        html = index.read_text(encoding="utf-8").replace(
            "</head>", f'<meta name="lite-prompt-token" content="{token}"></head>', 1
        )
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    if static_dir is not None and (static_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets"), name="assets")

    @app.get("/api/{rest:path}", include_in_schema=False)
    def unknown(rest: str) -> Response:
        return _error(404, f"no endpoint /api/{rest}", "not_found")

    return app
