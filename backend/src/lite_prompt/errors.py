"""Errors, each with the HTTP status and code the API answers with (design §12); the CLI exits 2
on any of them. `public()` is the one message both show."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from lite_prompt.redact import first_line


class LitePromptError(Exception):
    """Base of every error lite-prompt raises on purpose."""

    status = 500
    code = "internal"

    def public(self) -> str:
        return str(self)


class SourceError(LitePromptError):
    """A source that cannot be opened or a setting that cannot be used."""

    status = 400
    code = "bad_request"


class NotFound(LitePromptError):
    """An unknown repo, snapshot, prompt or revision."""

    status = 404
    code = "not_found"


class GitError(LitePromptError):
    """A git command failed; `stderr` is what git printed. Shown as its first line, redacted."""

    status = 500
    code = "git_error"

    def __init__(self, message: str, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr

    def public(self) -> str:
        return first_line(self.stderr) or str(self)


class GitTimeout(GitError):
    """A git command ran past its timeout."""

    status = 504
    code = "git_timeout"

    def public(self) -> str:
        return str(self)


class FetchFailed(LitePromptError):
    """A clone or fetch of a GitHub source failed. The message is one of the fixed texts of
    design §12, never git's output (that goes to the log, redacted)."""

    status = 502
    code = "fetch_failed"


class GitMissing(LitePromptError):
    """No usable git executable: absent, or older than lite-prompt needs."""

    code = "git_missing"


class NotText(LitePromptError):
    """A version that cannot be shown as text: a NUL byte in its first 8 KB, or not a regular
    file in the working copy (design §7)."""

    status = 422
    code = "not_text"


class TooLarge(LitePromptError):
    """A version over the 1 MB read limit (design §7)."""

    status = 422
    code = "too_large"


class RepoUnavailable(LitePromptError):
    """A GitHub repo that does not exist or is private, when opened without credentials (§19)."""

    status = 404
    code = "repo_unavailable"


class RepoTooLarge(LitePromptError):
    """A visitor's clone over `[open] max_clone_mb` (design §19.2); its directory is removed."""

    status = 413
    code = "repo_too_large"


class RateLimited(LitePromptError):
    """Too many requests from one client address: opens an hour (design §19.2), draft
    requests a minute (§21.3)."""

    status = 429
    code = "rate_limited"


class Busy(LitePromptError):
    """Another visitor's clone is running; one runs at a time (design §19.2)."""

    status = 429
    code = "busy"


class OpenDisabled(LitePromptError):
    """Served mode without `[open] enabled`: only the configured repos (design §17.1, §19)."""

    status = 405
    code = "open_disabled"


# A ValueError too, as DraftTooLarge: raised while a request model is validated, it reaches the
# app's validation handler, which answers with its own status and code (design §21.3).
class BadDraft(LitePromptError, ValueError):
    """A draft whose path label is not a relative, normal path, or a draft request that names
    two drafts (design §21.3)."""

    status = 400
    code = "bad_request"


class DraftTooLarge(LitePromptError, ValueError):
    """A draft text over the character limit (design §21)."""

    status = 400
    code = "draft_too_large"


class NotAFile(LitePromptError):
    """A draft path that names something other than a file in the snapshot (design §21)."""

    status = 400
    code = "not_a_file"


# --- P9 assistant (design §20.4): fixed messages, so no response ever carries a code, a model's
# words or an exception's text.


class _Fixed(LitePromptError):
    """An error whose message is fixed unless the raiser names one."""

    message = ""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)


class BadAssist(LitePromptError, ValueError):
    """An assistant request whose fields do not fit its task (a ValueError, as BadDraft: raised
    while the request model is validated)."""

    status = 400
    code = "bad_request"


class AssistDisabled(_Fixed):
    """No `[assist]` in the config: no assistant (design §20.3)."""

    status = 404
    code = "assist_disabled"
    message = "the assistant is not configured here"


class AssistCodeInvalid(_Fixed):
    """A missing or wrong assistant code (served mode)."""

    status = 403
    code = "assist_code_invalid"
    message = "this assistant code is not valid"


class AssistQuota(LitePromptError):
    """A limit is reached: wrong codes or calls per address, a code's or everyone's daily
    budget. The message names the limit and when it resets."""

    status = 429
    code = "assist_quota"


class AssistBusy(_Fixed):
    """Two assistant calls are running in this process already."""

    status = 429
    code = "assist_busy"
    message = "the assistant is answering two questions already; try again shortly"


class AssistFailed(_Fixed):
    """The model call failed or its answer did not validate; the log names the exception type,
    the response never more than this message."""

    status = 502
    code = "assist_failed"
    message = "the model did not answer, try again"


class AnswerNotFound(_Fixed):
    """A follow-up to an answer this server does not keep."""

    status = 404
    code = "answer_not_found"
    message = "this answer is not known here; press the button again"


def validation_problems(errors: Iterable[Mapping[str, Any]], root: str, *, skip: int = 0) -> str:
    """pydantic / FastAPI validation errors as one line, `location: message; …`, never echoing
    the offending value. `skip` drops leading location parts (FastAPI's "query")."""

    def where(loc: Sequence[object]) -> str:
        return ".".join(str(part) for part in loc[skip:]) or root

    return "; ".join(f"{where(e['loc'])}: {e['msg']}" for e in errors)
