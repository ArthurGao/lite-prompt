"""Request and response models of the API, and the checks a request runs while it is read; the
OpenAPI spec, and so the frontend's client, comes from these."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from lite_prompt.errors import BadDraft, DraftTooLarge


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(_Model):
    status: Literal["ok"]
    version: str


class RepoSummary(_Model):
    repo_id: str
    name: str
    kind: Literal["local", "github"]
    source: str
    ref: str
    sha: str
    branch: str | None
    # the configured repos (served) and the CLI's source (local); False: a repo a visitor opened
    # from the page (design §19.1), listed under "Recently opened"
    pinned: bool = True


class RepoDetail(RepoSummary):
    """One repo in full. Grows from P1: the config in effect, worktree mode (design §12)."""


class OpenLimits(_Model):
    """Served mode's limits on repos a visitor opens (design §19.2), shown on the home page."""

    clone_timeout_s: int
    max_clone_mb: int
    max_repos: int
    opens_per_ip_per_hour: int


class AppInfo(_Model):
    """What the home page may offer (design §19.1)."""

    mode: Literal["local", "served"]
    can_open: bool  # POST /api/repos is allowed
    open_kinds: list[Literal["github", "local"]]  # what the open box accepts
    limits: OpenLimits | None  # served mode with opening enabled


class OpenRequest(_Model):
    source: str = Field(min_length=1, max_length=300)  # owner/repo, a GitHub URL, or a local path
    ref: str | None = Field(default=None, min_length=1, max_length=200)


class ErrorInfo(_Model):
    code: str
    message: str


class ErrorBody(_Model):
    error: ErrorInfo


# --- P1-P3 (contracts first; design §7-§12). Field meanings are fixed here; tracks implement them.

Rev = str
"""A version's full commit sha, or "WORKTREE" for the working-copy pseudo-version (design §8.4)."""


class TokenCount(_Model):
    """An estimate, never exact (design §11): `estimate` None when no tokenizer, with `reason`."""

    estimate: int | None
    encoding: Literal["o200k_base"] = "o200k_base"
    reason: str | None = None


class PromptSummary(_Model):
    path: str  # the file the prompt lives in
    id: str  # what the history routes take as `path`: a prompt file's path, or path#symbol in code
    kind: Literal["file", "code"] = "file"
    # code prompts only (design §18): where the string is and how it was recognised
    language: Literal["csharp", "python", "typescript", "javascript"] | None = None
    symbol: str | None = None  # e.g. "PPMai.Service.DraftService.BuildPrompt.systemPrompt"
    line: int | None = None  # 1-based first line of the string at the snapshot
    confidence: float | None = None  # the static score, 0-1
    # how it became a prompt: static score, model review, the repo's config, or not decided yet
    detected_by: Literal["static", "model", "config", "uncertain"] | None = None
    reasons: list[str] = []  # the signals behind the score / the review, shown in the page
    versions: int
    last_change: str  # ISO 8601 author date of the newest version
    latest_mark: str | None  # newest release tag containing a version, if any (P2)
    modified: bool  # working copy differs (P2; always False before)


class PromptList(_Model):
    at: str  # the snapshot sha this list was read at
    prompts: list[PromptSummary]
    config_source: Literal[
        "default", "repo", "cli", "deploy"
    ]  # where the discovery rules came from
    config_error: str | None  # an invalid .lite-prompt.toml: the defaults were used


class Mark(_Model):
    tag: str
    differs: bool  # the tag was cut on a branch that changed the prompt (design §8.3)


class Version(_Model):
    rev: Rev
    kind: Literal["commit", "worktree", "deleted"]  # deleted: removed in the working copy
    number: int | None  # 1 = oldest; None for the working copy
    author: str | None
    date: str | None  # ISO 8601 author date
    subject: str | None
    is_merge: bool
    blob: str | None  # git blob sha of the content; None when deleted
    path: str  # the file the prompt lives in at this version (renames)
    id: str  # the prompt's id at this version: `path`, or path#symbol for a prompt in code
    marks: list[Mark]
    tokens: TokenCount | None  # always None in a list: it reads no blobs (design §7); see Content


class VersionList(_Model):
    at: str
    path: str  # the file, at the snapshot
    id: str  # the prompt (= path for a prompt file)
    versions: list[Version]  # newest first; WORKTREE first when present
    history_start: Literal["root", "added"]  # "added": history starts at an addition (§8.1)


class ParseError(_Model):
    line: int | None
    message: str


class Variables(_Model):
    """What a template asks of its caller (design §10)."""

    variables: list[str]
    attributes: list[str]  # dotted; on a loop variable reported as `hits[].title`
    references: list[str]  # include / import / extends with a constant name
    dynamic_references: int  # includes with a non-constant name
    filters: list[str]
    parse_error: ParseError | None  # set when the template did not parse; lists are then empty


class CodeContext(_Model):
    """The code around a prompt found in a source file (design §18.5), at that version."""

    first_line: int  # 1-based line of `lines[0]`
    lines: list[str]
    string_first: int  # the string's own lines, 1-based, within the file
    string_last: int


class Content(_Model):
    at: str
    path: str  # the file the text lives in at that version
    id: str  # the prompt's id at that version (`path` for a prompt file)
    rev: Rev
    text: str
    blob: str | None
    tokens: TokenCount
    variables: Variables | None  # None for files that are not templates
    code_context: CodeContext | None = None  # code prompts: the lines around the string


class Side(_Model):
    """A known version: a prompt's id and one of its revs, checked against the allow-list."""

    path: str
    rev: Rev


class DraftRef(_Model):
    """A draft side as a response names it (design §21.3): its label, never its text."""

    path: str
    draft: Literal[True]


class DiffSummary(_Model):
    lines_added: int
    lines_removed: int
    lines_changed: int
    words_added: int
    words_removed: int


class Span(_Model):
    start: int  # character offsets into DiffLine.text
    end: int
    kind: Literal["equal", "delete", "insert"]


class DiffLine(_Model):
    kind: Literal["equal", "delete", "insert"]
    left_no: int | None  # 1-based line numbers
    right_no: int | None
    text: str  # without the newline
    spans: list[Span] | None  # word-level highlights inside a changed line
    whitespace_only: bool


class Hunk(_Model):
    left_start: int
    left_len: int
    right_start: int
    right_len: int
    lines: list[DiffLine]


class CategoryDiff(_Model):
    added: list[str]
    removed: list[str]
    unchanged: list[str]


class VariableDiff(_Model):
    variables: CategoryDiff
    attributes: CategoryDiff
    references: CategoryDiff
    filters: CategoryDiff
    left_error: ParseError | None
    right_error: ParseError | None


class TokenDelta(_Model):
    left: TokenCount
    right: TokenCount


class Diff(_Model):
    at: str
    left: Side | DraftRef
    right: Side | DraftRef
    summary: DiffSummary
    newline_style_changed: bool
    coarse: bool  # line alignment was approximated: a side over 5 000 lines or the work budget
    # ran out (design §9)
    inline_skipped: bool  # a replace block too large for word-level spans
    hunks: list[Hunk]
    variables: VariableDiff | None  # None when neither side is a template
    tokens: TokenDelta


# --- P9 drafts (design §21.3): text the browser keeps, sent for the server to compute on.
# A draft's own checks run here, while the request is read, so before any git call: the size
# cap (DraftTooLarge) and the label (BadDraft). The app answers with their own status and code,
# the cap first when both fail (design §21.6).

MAX_DRAFT_CHARS = 100_000
"""Longest draft text the draft routes take."""
MAX_LABEL_CHARS = 255


def normal_relative(path: str) -> bool:
    """No empty, `.` or `..` segment: so no leading `/`, `//` or trailing `/`, never outside."""
    return all(part not in ("", ".", "..") for part in path.split("/"))


def check_label(path: str) -> str:
    """`path` itself when it is a usable label: relative, at most 255 characters, no `..` or `.`
    segment, no empty segment (so no leading `/`, `//` or trailing `/`), no
    control character (NUL, newline, tab, DEL ...), no backslash,
    no double quote (git would read the header path as quoted)."""
    if not path or len(path) > MAX_LABEL_CHARS:
        raise BadDraft("a draft path is 1 to 255 characters")
    if any(ord(c) < 0x20 or ord(c) == 0x7F or c in '\\"' for c in path):
        raise BadDraft("a draft path has no control character, backslash or double quote")
    if not normal_relative(path):
        raise BadDraft("a draft path is relative, with no empty, '.' or '..' segment")
    return path


def check_draft_text(text: str) -> str:
    if len(text) > MAX_DRAFT_CHARS:
        raise DraftTooLarge(f"a draft is at most {MAX_DRAFT_CHARS} characters")
    return text


DraftLabel = Annotated[str, AfterValidator(check_label)]
"""A draft's path: only a label, never opened."""
DraftText = Annotated[str, AfterValidator(check_draft_text)]


class DraftSide(_Model):
    """A draft in a request: its text and a path that is only a label (never opened)."""

    path: DraftLabel
    text: DraftText


class DraftDiffRequest(_Model):
    at: str
    left: Side | DraftSide  # at most one side is a draft
    right: Side | DraftSide
    context: int = Field(default=3, ge=-1)


class DraftAnalyzeRequest(_Model):
    at: str
    path: DraftLabel  # a prompt in code's id (path#symbol) reads its placeholders
    text: DraftText


class DraftAnalysis(_Model):
    """The editor's live footer: the draft's token estimate and template variables."""

    tokens: TokenCount
    variables: Variables | None


class DraftPatchRequest(_Model):
    at: str
    base: Side | None  # the version the draft edits; None: a new file
    path: DraftLabel  # the label both sides of the patch name
    text: DraftText
