"""The deploy config, `lite-prompt.toml` (design §17.2): which repos to show and, in served mode,
the public origin. Parsed with tomllib and validated by pydantic; unknown keys are refused (a
secret belongs in the environment, never here) and errors never echo a value."""

import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lite_prompt.errors import SourceError, validation_problems
from lite_prompt.github import looks_like_github


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RepoEntry(_Model):
    source: str = Field(min_length=1)  # a GitHub source (§6); local mode also takes a path
    ref: str | None = None  # a branch or tag; default: the remote's default branch


class DeployConfig(_Model):
    mode: Literal["local", "served"] = "local"
    public_origin: str | None = None  # what the browser sees; required to serve (§17.1)
    cors_origin: str | None = None  # the page's origin when it runs elsewhere (Vercel, §17.6)
    refresh_minutes: int = Field(default=10, ge=1)
    repos: list[RepoEntry] = Field(min_length=1)

    @field_validator("public_origin", "cors_origin")
    @classmethod
    def _origin(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parts = urlsplit(value.strip())
        if parts.scheme.lower() != "https":
            raise ValueError("must be an https:// URL")
        try:
            port = parts.port
        except ValueError:
            raise ValueError("must be an origin: https://host[:port]") from None
        if (
            not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or parts.path not in ("", "/")
            or parts.query
            or parts.fragment
        ):
            raise ValueError("must be an origin: https://host[:port]")
        return f"https://{parts.hostname}" + (f":{port}" if port not in (None, 443) else "")

    @model_validator(mode="after")
    def _served(self) -> "DeployConfig":
        """Served mode shows GitHub sources only, at a known origin (design §17.1)."""
        if self.mode != "served":
            return self
        if self.public_origin is None:
            raise ValueError("served mode needs public_origin (what the browser sees)")
        for entry in self.repos:
            if not looks_like_github(entry.source):
                raise ValueError(f"served mode shows GitHub sources only; {entry.source!r} is not")
        return self


def load_config(path: Path) -> DeployConfig:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SourceError(f"cannot read the deploy config {path}: {exc.strerror}") from None
    except tomllib.TOMLDecodeError as exc:
        raise SourceError(f"the deploy config {path} is not valid TOML: {exc}") from None
    try:
        return DeployConfig.model_validate(data)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False)
        problems = validation_problems(errors, "config")
        raise SourceError(f"invalid deploy config {path}: {problems}") from None
