"""The deploy config, `lite-prompt.toml` (design §17.2): which repos to show, in served mode the
public origin, and optionally the model review of uncertain prompts in code (`[review]`, §18.3).
Parsed with tomllib and validated by pydantic; unknown keys are refused (a secret belongs in the
environment, never here) and errors never echo a value."""

import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lite_prompt import assist, review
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


def _validated_models(value: dict[str, Any]) -> dict[str, Any]:
    """Validated as lite-model's ModelsConfig now, so a bad one stops the start; kept as a dict,
    so lite-model is imported only when a config has `[review]` or `[assist]`. The problems name
    fields, never their values."""
    from lite_model import ModelsConfig

    try:
        ModelsConfig.model_validate(value)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_url=False, include_context=False)
        raise ValueError(validation_problems(errors, "models")) from None
    return value


class ReviewConfig(_Model):
    """`[review]`: the model that reviews uncertain prompts in code (design §18.3). `models` is a
    lite-model `ModelsConfig` (backend, model, backends, roles, ...); keys come from the
    environment variables it names (`api_key_env`), never from this file."""

    max_calls_per_day: int = Field(default=DEFAULT_MAX_CALLS_PER_DAY, ge=0)
    models: dict[str, Any]

    @field_validator("models")
    @classmethod
    def _models(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validated_models(value)


DEFAULT_CODES_ENV = "LITE_PROMPT_ASSIST_CODES"
# the codes' variable is one of lite-prompt's own, which no git call inherits (git.py)
CODES_ENV_PATTERN = r"^LITE_PROMPT_[A-Z0-9_]+$"
_CODE_NAME = re.compile(r"[a-z0-9-]{1,32}")
_MIN_CODE_LENGTH = 20


class AssistConfig(_Model):
    """`[assist]`: the model assistant behind access codes (design §20.3). `models` is a
    lite-model `ModelsConfig` for the role `prompt.assist`. The codes themselves are never in
    this file: `codes_env` names the environment variable that holds them, a LITE_PROMPT_ one
    (a refusal names the field, never what was written there)."""

    codes_env: str = Field(default=DEFAULT_CODES_ENV, pattern=CODES_ENV_PATTERN)
    calls_per_code_per_day: int = Field(default=30, ge=0)
    calls_per_day: int = Field(default=100, ge=0)
    calls_per_ip_per_minute: int = Field(default=5, ge=1)
    bad_codes_per_ip_per_hour: int = Field(default=10, ge=1)
    models: dict[str, Any]

    @field_validator("models")
    @classmethod
    def _models(cls, value: dict[str, Any]) -> dict[str, Any]:
        return _validated_models(value)


def parse_codes(raw: str, env_name: str = DEFAULT_CODES_ENV) -> dict[str, str]:
    """`name:code,name:code` into {name: code}. Spaces around entries, names and codes are
    trimmed. A refusal names the variable and the entry's position, never any part of a code."""

    def refuse(why: str) -> SourceError:
        return SourceError(f"{env_name} is not usable: {why}")

    if not raw.strip():
        raise refuse("it is empty; expected name:code,name:code")
    codes: dict[str, str] = {}
    for index, entry in enumerate(raw.split(","), start=1):
        name, sep, code = (part.strip() for part in entry.partition(":"))
        if not sep:
            raise refuse(f"entry {index} is not name:code")
        if not _CODE_NAME.fullmatch(name):
            raise refuse(f"entry {index}: a name is 1 to 32 characters of a-z, 0-9 and -")
        if len(code) < _MIN_CODE_LENGTH:
            raise refuse(f"entry {index}: a code is at least {_MIN_CODE_LENGTH} characters")
        if any(c in ",:" or c.isspace() for c in code):
            raise refuse(f"entry {index}: a code has no comma, colon or whitespace")
        if name in codes:
            raise refuse(f"entry {index}: the name is used twice")
        if code in codes.values():
            raise refuse(f"entry {index}: the code is used twice")
        codes[name] = code
    return codes


def load_codes(config: AssistConfig, environ: Mapping[str, str]) -> dict[str, str]:
    """The access codes from the environment variable `config.codes_env`; a served config with
    `[assist]` and no valid code is refused (design §20.3)."""
    return parse_codes(environ.get(config.codes_env, ""), config.codes_env)


def secret_env_names(config: "DeployConfig") -> set[str]:
    """The variables that hold model keys for `[review]` and `[assist]` (`review.model_key_envs`),
    whatever they are named: the start keeps them from git (`git.hide_from_git`), as it keeps
    every LITE_PROMPT_ variable. Call it after the model clients are built."""
    names: set[str] = set()
    if config.review is not None:
        names |= review.model_key_envs(config.review.models, review.ROLE)
    if config.assist is not None:
        names |= review.model_key_envs(config.assist.models, assist.ROLE)
    return names


class DeployConfig(_Model):
    mode: Literal["local", "served"] = "local"
    public_origin: str | None = None  # what the browser sees; required to serve (§17.1)
    cors_origin: str | None = None  # the page's origin when it runs elsewhere (Vercel, §17.6)
    refresh_minutes: int = Field(default=10, ge=1)
    repos: list[RepoEntry] = Field(min_length=1)
    review: ReviewConfig | None = None  # none: no model review, no lite-model client
    assist: AssistConfig | None = None  # none: no assistant, no model client for it (design §20)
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
