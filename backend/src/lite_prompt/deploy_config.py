"""The deploy config, `lite-prompt.toml` (design §17.2): which repos to show, in served mode the
public origin, and optionally the model review of uncertain prompts in code (`[review]`, §18.3).
Parsed with tomllib and validated by pydantic; unknown keys are refused (a secret belongs in the
environment, never here) and errors never echo a value."""

import tomllib
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lite_prompt.errors import SourceError, validation_problems
from lite_prompt.github import looks_like_github
from lite_prompt.review import DEFAULT_MAX_CALLS_PER_DAY


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RepoEntry(_Model):
    source: str = Field(min_length=1)  # a GitHub source (§6); local mode also takes a path
    ref: str | None = None  # a branch or tag; default: the remote's default branch


class OpenConfig(_Model):
    """`[open]`: whether visitors may open any public GitHub repo, and the limits (design §19.2;
    the owner's "moderate" values are the defaults)."""

    enabled: bool = False
    clone_timeout_s: int = Field(default=120, ge=10, le=600)
    max_clone_mb: int = Field(default=300, ge=1, le=10_000)
    max_repos: int = Field(default=20, ge=1, le=500)
    opens_per_ip_per_hour: int = Field(default=10, ge=1, le=1000)


class ReviewConfig(_Model):
    """`[review]`: the model that reviews uncertain prompts in code (design §18.3). `models` is a
    lite-model `ModelsConfig` (backend, model, backends, roles, ...); keys come from the
    environment variables it names (`api_key_env`), never from this file."""

    max_calls_per_day: int = Field(default=DEFAULT_MAX_CALLS_PER_DAY, ge=0)
    models: dict[str, Any]

    @field_validator("models")
    @classmethod
    def _models(cls, value: dict[str, Any]) -> dict[str, Any]:
        """Validated as lite-model's ModelsConfig now, so a bad one stops the start; kept as a
        dict, so lite-model is imported only when a config has `[review]`. The problems name
        fields, never their values."""
        from lite_model import ModelsConfig

        try:
            ModelsConfig.model_validate(value)
        except ValidationError as exc:
            errors = exc.errors(include_input=False, include_url=False, include_context=False)
            raise ValueError(validation_problems(errors, "models")) from None
        return value


class DeployConfig(_Model):
    mode: Literal["local", "served"] = "local"
    public_origin: str | None = None  # what the browser sees; required to serve (§17.1)
    cors_origin: str | None = None  # the page's origin when it runs elsewhere (Vercel, §17.6)
    refresh_minutes: int = Field(default=10, ge=1)
    repos: list[RepoEntry] = Field(min_length=1)
    review: ReviewConfig | None = None  # none: no model review, no lite-model client
    open: OpenConfig = OpenConfig()  # visitors opening public GitHub repos (design §19)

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
