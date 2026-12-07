"""Discovery rules (design §7): the defaults, and a repo's `.lite-prompt.toml`, read at the snapshot
(never from the working tree), parsed with tomllib and validated by pydantic (design §13.6)."""

import tomllib
from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lite_prompt.errors import validation_problems

CONFIG_PATH = ".lite-prompt.toml"
MAX_CONFIG_BYTES = 64 * 1024

Pattern = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^[^\x00\n]+$")]
Patterns = Annotated[list[Pattern], Field(max_length=200)]


class RepoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    include: Patterns = ["**/prompts/**"]
    exclude: Patterns = ["**/.venv/**", "**/node_modules/**", "**/__pycache__/**"]
    extensions: Patterns = [
        ".j2",
        ".jinja",
        ".jinja2",
        ".md",
        ".markdown",
        ".txt",
        ".prompt",
        ".tmpl",
        ".yaml",
        ".yml",
        ".json",
        ".toml",
        ".xml",
    ]
    tag_pattern: Pattern = "v*"


DEFAULTS = RepoConfig()


def parse_repo_config(raw: bytes) -> RepoConfig:
    """A `.lite-prompt.toml`'s rules; a key it does not set keeps its default. ValueError with a
    one-line, user-facing message when the file is not UTF-8, not TOML or not valid."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("not UTF-8 text") from exc
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML: {exc}") from exc
    try:
        return RepoConfig.model_validate(data)
    except ValidationError as exc:
        raise ValueError(validation_problems(_errors(exc), "file")) from exc


def with_overrides(base: RepoConfig, overrides: Mapping[str, object]) -> RepoConfig:
    """`base` with the command line's keys replacing its own (design §7: the command line wins).
    ValueError naming the key when an override is not a valid rule."""
    try:
        return RepoConfig.model_validate(base.model_dump() | dict(overrides))
    except ValidationError as exc:
        raise ValueError(validation_problems(_errors(exc), "override")) from exc


def _errors(exc: ValidationError) -> list[Any]:
    return exc.errors(include_input=False, include_url=False)
