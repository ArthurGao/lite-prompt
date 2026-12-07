"""The viewer's HTTP API (design §12) and the built single-page app with this process's token."""

from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from lite_prompt import __version__, tokens
from lite_prompt.code.identity import Scanner
from lite_prompt.contracts import (
    AppInfo,
    Content,
    Diff,
    ErrorBody,
    Health,
    OpenRequest,
    PromptList,
    RepoDetail,
    RepoSummary,
    Side,
    VersionList,
)
from lite_prompt.errors import LitePromptError, OpenDisabled, validation_problems
from lite_prompt.history import History
from lite_prompt.review import Reviewer
from lite_prompt.server.guard import Guard, Served, error_body
from lite_prompt.sources import Repos
from lite_prompt.tokens import Counter
from lite_prompt.visitors import Visitors

NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>lite-prompt</title>
<p>The viewer's page is not built. From <code>backend/</code> run
<code>uv run python scripts/build_frontend.py</code>; the API under <code>/api</code> works
without it.</p>"""


def _error(status: int, message: str, code: str) -> Response:
    return Response(error_body(message, code), status_code=status, media_type="application/json")


def client_address(request: Request) -> str:
    """Served mode's client: the last `X-Forwarded-For` entry, the address Caddy saw (the guard
    let the request in only with the proxy secret, so the proxy set it); else the peer."""
    forwarded = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    last = forwarded[-1].strip()
    if last:
        return last
    return request.client.host if request.client else "unknown"


def create_app(
    repos: Repos,
    *,
    token: str,
    static_dir: Path | None,
    origins: set[str],
    served: Served | None = None,
    counter: Counter | None = None,
    scanner: Scanner | None = None,
    reviewer: Reviewer | None = None,
    review_on_build: bool = True,
    visitors: Visitors | None = None,
) -> FastAPI:
    """`served`: served mode's guard settings (design §17.3); None for local mode. `counter`:
    the token estimate (design §11); default tiktoken's o200k_base. `scanner`: finds prompts in
    source files (design §18.1); default the tree-sitter scanner. `reviewer`: the model review of
    uncertain prompts in code (§18.3); None: no review. `review_on_build`: index building submits
    to it (local mode); served mode passes False and submits from the background pass only.
    `visitors`: served mode with `[open] enabled` (design §19): visitors open public GitHub
    repos within its limits; None there: `POST /api/repos` is 405. Ignored in local mode."""
    app = FastAPI(
        title="lite-prompt",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        # operationId = the route function's name, so the generated client reads listRepos()
        generate_unique_id_function=lambda route: route.name,
        # one error shape for every failure (design §12); declaring 4XX also keeps FastAPI from
        # documenting its own 422 validation body, which this app never sends
        responses={
            "4XX": {"model": ErrorBody, "description": "Bad input, unknown resource, unreadable"},
            "5XX": {"model": ErrorBody, "description": "git failed, timed out or unreachable"},
        },
    )
    app.add_middleware(Guard, origins=origins, token=token, served=served)

    @app.exception_handler(LitePromptError)
    async def _lite_prompt_error(_: Request, exc: LitePromptError) -> Response:
        return _error(exc.status, exc.public(), exc.code)

    @app.exception_handler(RequestValidationError)
    async def _bad_parameters(_: Request, exc: RequestValidationError) -> Response:
        return _error(400, validation_problems(exc.errors(), "request", skip=1), "bad_request")

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(status="ok", version=__version__)

    @app.get("/api/info", response_model=AppInfo)
    def getInfo() -> AppInfo:
        """What the home page may offer (design §19.1)."""
        if served is None:
            return AppInfo(mode="local", can_open=True, open_kinds=["github", "local"], limits=None)
        return AppInfo(
            mode="served",
            can_open=visitors is not None,
            open_kinds=["github"],
            limits=visitors.limits() if visitors is not None else None,
        )

    @app.post("/api/repos", response_model=RepoDetail)
    def openRepo(body: OpenRequest, request: Request) -> RepoDetail:
        """Open a repo (design §6, §19.1); it is ready when this returns."""
        # served mode: a public GitHub repo, within the `[open]` limits (design §19.2)
        if served is None:
            return repos.open_source(body.source, body.ref)
        if visitors is None:
            raise OpenDisabled("this viewer shows only its configured repositories")
        return visitors.open(body.source, body.ref, client_address(request))

    @app.get("/api/repos", response_model=list[RepoSummary])
    def listRepos() -> list[RepoSummary]:  # the operationId the client uses
        return repos.list()

    @app.get("/api/repos/{repo_id}", response_model=RepoDetail)
    def getRepo(repo_id: str) -> RepoDetail:
        return repos.get(repo_id)

    @app.post("/api/repos/{repo_id}/refresh", response_model=RepoDetail)
    def refreshRepo(repo_id: str) -> RepoDetail:
        """GitHub sources: fetch (at most once a minute per repo); both: re-resolve the ref."""
        return repos.refresh(repo_id)

    # History routes (design §12). `at` is a snapshot sha this process resolved; `path` / `rev` are
    # checked against the allow-list (§13) before any git call. A `path` is a prompt's id: a
    # prompt file's path, or `path#symbol[@n]` for a prompt in code (§18.4; `#` URL-encoded).
    history = History(
        counter or tokens.default_counter(),
        scanner=scanner,
        reviewer=reviewer,
        review_on_build=review_on_build,
    )
    app.state.history = history

    # Each read holds its repo (`repos.reading`), so a visitor repo is never removed under it.
    @app.get("/api/repos/{repo_id}/prompts", response_model=PromptList)
    def listPrompts(repo_id: str, at: str) -> PromptList:
        with repos.reading(repo_id, at) as snapshot:
            return history.prompts(snapshot)

    @app.get("/api/repos/{repo_id}/versions", response_model=VersionList)
    def listVersions(repo_id: str, at: str, path: str) -> VersionList:
        with repos.reading(repo_id, at) as snapshot:
            return history.versions(snapshot, path)

    @app.get("/api/repos/{repo_id}/content", response_model=Content)
    def getContent(repo_id: str, at: str, path: str, rev: str) -> Content:
        with repos.reading(repo_id, at) as snapshot:
            return history.content(snapshot, path, rev)

    @app.get("/api/repos/{repo_id}/diff", response_model=Diff)
    def getDiff(
        repo_id: str,
        at: str,
        left_path: str,
        left_rev: str,
        right_path: str,
        right_rev: str,
        context: Annotated[int, Query(ge=-1)] = 3,
    ) -> Diff:
        with repos.reading(repo_id, at) as snapshot:
            return history.diff(
                snapshot,
                Side(path=left_path, rev=left_rev),
                Side(path=right_path, rev=right_rev),
                context=context,
            )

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
