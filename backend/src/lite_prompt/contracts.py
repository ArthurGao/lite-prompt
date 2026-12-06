"""Response models of the API; the OpenAPI spec, and so the frontend's client, comes from these."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Health(_Model):
    status: Literal["ok"]
    version: str


class RepoSummary(_Model):
    repo_id: str
    name: str
    kind: Literal["local"]
    source: str
    ref: str
    sha: str
    branch: str | None


class RepoDetail(RepoSummary):
    """One repo in full. Grows from P1: the config in effect, worktree mode (design §12)."""


class ErrorInfo(_Model):
    code: str
    message: str


class ErrorBody(_Model):
    error: ErrorInfo
