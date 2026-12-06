"""Errors, each with the HTTP status and code the API answers with (design §12); the CLI exits 2
on any of them. `public()` is the one message both show."""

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


class GitMissing(LitePromptError):
    """No usable git executable: absent, or older than lite-prompt needs."""

    code = "git_missing"


class NotImplementedYet(LitePromptError):
    """A route whose contract exists before its stage lands (contracts first)."""

    status = 501
    code = "not_implemented"
