"""The viewer's HTTP API (design §12) and the built single-page app with this process's token."""

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, Response
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles

from lite_prompt import __version__, assist, tokens
from lite_prompt.assistant import Assistant
from lite_prompt.code.identity import Scanner
from lite_prompt.contracts import (
    AppInfo,
    AssistAnswer,
    AssistCheck,
    AssistCheckRequest,
    AssistInfo,
    AssistLimits,
    AssistRequest,
    Content,
    Diff,
    DraftAnalysis,
    DraftAnalyzeRequest,
    DraftDiffRequest,
    DraftPatchRequest,
    ErrorBody,
    Health,
    OpenRequest,
    PromptList,
    RepoDetail,
    RepoSummary,
    Side,
    VersionList,
)
from lite_prompt.errors import (
    AssistDisabled,
    BadAssist,
    DraftTooLarge,
    LitePromptError,
    OpenDisabled,
    validation_problems,
)
from lite_prompt.history import History
from lite_prompt.review import Reviewer
from lite_prompt.server.guard import MAX_BODY, Guard, Served, error_body
from lite_prompt.sources import Repos
from lite_prompt.tokens import Counter
from lite_prompt.visitors import RateLimiter, Visitors

NO_FRONTEND = """<!doctype html><meta charset="utf-8"><title>lite-prompt</title>
<p>The viewer's page is not built. From <code>backend/</code> run
<code>uv run python scripts/build_frontend.py</code>; the API under <code>/api</code> works
without it.</p>"""


ERRORS = {
    "4XX": "Bad input, unknown resource, unreadable",
    "5XX": "git failed, timed out or unreachable",
}
DRAFT_LIMIT = "at most 60 draft requests a minute from one address; try again shortly"
# A write's body on the draft routes, and on the assistant's: a 100 000-character draft of
# 4-byte characters (400 000 bytes) with, on /assist, the largest first answer a page sends back
# (about 133 000 bytes in 4-byte characters; control characters but tabs and line endings are
# refused) and a 4-byte label and question (about 6 000): 538 725 bytes measured, so for text
# without control characters the character caps speak first; a draft dense in control characters
# (six bytes each once JSON-escaped) may meet the body cap first, 413 (design §21.6).
MAX_DRAFT_BODY = 512 * 1024
MAX_ASSIST_BODY = 640 * 1024
LOCAL_CLIENT = "loopback"  # the client of an assistant without codes: it has no per-address limit


def error_responses(*, spelled_out: bool = False) -> dict[int | str, dict[str, Any]]:
    """4XX / 5XX as ErrorBody (design §12). FastAPI documents an error `model` under the route's
    own media type, which also puts ErrorBody in the schema's components; a route whose media
    type is not JSON (the patch's text/x-diff) spells the JSON body out instead, `spelled_out`.
    tests/unit/test_openapi.py::test_errors_are_declared_once_in_the_envelope checks every
    operation's errors resolve to that ErrorBody."""
    if not spelled_out:
        return {status: {"model": ErrorBody, "description": d} for status, d in ERRORS.items()}
    schema = {"$ref": "#/components/schemas/ErrorBody"}
    return {
        status: {"description": d, "content": {"application/json": {"schema": schema}}}
        for status, d in ERRORS.items()
    }


class PatchResponse(Response):
    """A draft's patch (design §21.3); FastAPI documents its media type as a string body."""

    media_type = "text/x-diff"


def _attachment(path: str) -> str:
    """Content-Disposition for `<basename of path>.patch`. `check_label` already refused quotes,
    backslashes and control characters; a name outside ASCII goes in RFC 6266's `filename*`,
    as header values are Latin-1, after an ASCII `filename` for clients without it (§4.3)."""
    name = path.rsplit("/", 1)[-1] + ".patch"
    if name.isascii():
        return f'attachment; filename="{name}"'
    return f"attachment; filename=\"draft.patch\"; filename*=UTF-8''{quote(name, safe='')}"


def _own_error(error: Any) -> bool:
    """A validation error raised by one of lite-prompt's own errors (a request model's check)."""
    return isinstance(error.get("ctx", {}).get("error"), LitePromptError)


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
    assistant: Assistant | None = None,
) -> FastAPI:
    """`served`: served mode's guard settings (design §17.3); None for local mode. `counter`:
    the token estimate (design §11); default tiktoken's o200k_base. `scanner`: finds prompts in
    source files (design §18.1); default the tree-sitter scanner. `reviewer`: the model review of
    uncertain prompts in code (§18.3); None: no review. `review_on_build`: index building submits
    to it (local mode); served mode passes False and submits from the background pass only.
    `visitors`: served mode with `[open] enabled` (design §19): visitors open public GitHub
    repos within its limits; None there: `POST /api/repos` is 405. Ignored in local mode.
    `assistant`: the prompt assistant of `[assist]` (design §20); None: its routes are 404."""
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
        responses=error_responses(),
    )

    @app.exception_handler(LitePromptError)
    async def _lite_prompt_error(_: Request, exc: LitePromptError) -> Response:
        return _error(exc.status, exc.public(), exc.code)

    @app.exception_handler(RequestValidationError)
    async def _bad_parameters(_: Request, exc: RequestValidationError) -> Response:
        # a request model's own check (a draft's size or label) keeps its status and code, the
        # size cap first (design §21.6)
        own = [e["ctx"]["error"] for e in exc.errors() if _own_error(e)]
        if own:
            first = min(own, key=lambda error: not isinstance(error, DraftTooLarge))
            return _error(first.status, first.public(), first.code)
        return _error(400, validation_problems(exc.errors(), "request", skip=1), "bad_request")

    @app.get("/api/health", response_model=Health)
    def health() -> Health:
        return Health(status="ok", version=__version__)

    @app.get("/api/info", response_model=AppInfo)
    def getInfo() -> AppInfo:
        """What the home page may offer (design §19.1)."""
        shown = None
        if assistant is not None:
            limits = AssistLimits(
                calls_per_code_per_day=assistant.config.calls_per_code_per_day,
                calls_per_day=assistant.config.calls_per_day,
            )
            shown = AssistInfo(needs_code=assistant.needs_code, limits=limits)
        if served is None:
            return AppInfo(
                mode="local",
                can_open=True,
                open_kinds=["github", "local"],
                limits=None,
                assist=shown,
            )
        return AppInfo(
            mode="served",
            can_open=visitors is not None,
            open_kinds=["github"],
            limits=visitors.limits() if visitors is not None else None,
            assist=shown,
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

    # Draft routes (design §21.3): computed on text the browser sends, never stored; the request
    # models check a draft's size and label. Served mode limits them per client address (60 a
    # minute, all three together); local mode does not. They alone take a large body (the guard).
    draft = "/api/repos/{repo_id}/draft"
    limited: list[Any] = []  # the routes' dependencies
    if served is not None:
        draft_limiter = RateLimiter(60, 60.0, message=DRAFT_LIMIT)

        def count_draft(request: Request) -> None:
            draft_limiter.hit(client_address(request))

        limited.append(Depends(count_draft))

    @app.post(f"{draft}/diff", response_model=Diff, dependencies=limited)
    def draftDiff(repo_id: str, body: DraftDiffRequest) -> Diff:
        """A draft against a known version; the draft side is named, never echoed."""
        with repos.reading(repo_id, body.at) as snapshot:
            return history.diff(snapshot, body.left, body.right, context=body.context)

    @app.post(f"{draft}/analyze", response_model=DraftAnalysis, dependencies=limited)
    def draftAnalyze(repo_id: str, body: DraftAnalyzeRequest) -> DraftAnalysis:
        """Tokens and template variables of a draft, for the editor's footer."""
        with repos.reading(repo_id, body.at) as snapshot:  # an unknown snapshot is 404
            return history.draft_analyze(snapshot, body.path, body.text)

    @app.post(
        f"{draft}/patch",
        response_class=PatchResponse,
        responses=error_responses(spelled_out=True),
        dependencies=limited,
    )
    def draftPatch(repo_id: str, body: DraftPatchRequest) -> PatchResponse:
        """A patch `git apply` accepts (base → draft, or a new file), as a download."""
        with repos.reading(repo_id, body.at) as snapshot:
            patch = history.draft_patch(snapshot, body.base, body.path, body.text)
        return PatchResponse(patch, headers={"Content-Disposition": _attachment(body.path)})

    # The assistant (design §20.4, §20.6, §21.6). Order of checks: an assistant at all → the
    # code, once (`admit`, before the repository is read, so no request without one learns
    # anything of it) → the allow-list (every version side through `content`, before any
    # budget) → the assistant's own: the stored answer (the diff is built only on a miss), then
    # the limits and budgets, then the model. A follow-up by `answer_id` reads no side: the
    # stored record holds the data block that passed the allow-list. A request with a draft
    # side (at most one) has no stored answer: none is read or written (`answer_key=None`), and
    # its follow-up carries the draft and the first answer again.
    def need_assistant() -> Assistant:
        if assistant is None:
            raise AssistDisabled()
        return assistant

    def client_of(helper: Assistant, request: Request) -> str:
        # an assistant with codes (served mode) limits each address; one without has no limit
        return client_address(request) if helper.needs_code else LOCAL_CLIENT

    @app.post("/api/assist/check", response_model=AssistCheck)
    def checkAssistCode(body: AssistCheckRequest, request: Request) -> AssistCheck:
        """Accept a code before any model call; local mode needs none ("local")."""
        helper = need_assistant()
        name, remaining = helper.check(body.code, client_of(helper, request))
        return AssistCheck(name=name, remaining_today=remaining)

    assist_path = "/api/repos/{repo_id}/assist"

    @app.post(assist_path, response_model=AssistAnswer)
    def askAssistant(repo_id: str, body: AssistRequest, request: Request) -> AssistAnswer:
        """Ask the model about a change or a prompt, or one follow-up on its answer."""
        helper = need_assistant()
        who = helper.admit(body.code, client_of(helper, request))
        follow_up = body.follow_up
        if follow_up is not None and follow_up.answer_id is not None:
            return helper.ask_follow_up(who, body.task, follow_up.answer_id, follow_up.question)
        make: Callable[[], assist.ChangeInput | assist.ImproveInput]
        left, right, target = body.left, body.right, body.target
        with repos.reading(repo_id, body.at) as snapshot:
            if body.task == "review_change" and left is not None and right is not None:
                parts, make = history.change_input(snapshot, left, right)
            elif body.task == "improve" and target is not None:
                parts, make = history.improve_input(snapshot, target)
            else:  # AssistRequest's own check refuses these first
                raise BadAssist("review_change takes left and right; improve takes a target")

        # a draft's answer is never stored (design §21.6); its follow-up carries the first one
        # (AssistRequest admits a first_answer only beside a draft)
        key = None if body.drafts else assist.answer_id(body.task, parts, helper.model_id)
        again = None
        if follow_up is not None and follow_up.first_answer is not None:
            again = (follow_up.first_answer, follow_up.question)
        return helper.ask(who, body.task, key, lambda: assist.data_block(make()), follow_up=again)

    # exactly these routes' paths take a large body (design §20.9, §21.3): a lookalike
    # (`/draft/Diff`, `/draft/diff/x`, `/assist/x`) keeps the guard's 4 KB
    large = [
        (route.path_regex, MAX_ASSIST_BODY if route.path == assist_path else MAX_DRAFT_BODY)
        for route in app.routes
        if isinstance(route, APIRoute)
        and (route.path.startswith(f"{draft}/") or route.path == assist_path)
    ]

    def body_limit(path: str) -> int:
        return next((limit for pattern, limit in large if pattern.fullmatch(path)), MAX_BODY)

    app.add_middleware(
        Guard,
        origins=origins,
        token=token,
        served=served,
        body_limit=body_limit,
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
