"""Discovery rules (design §7): the defaults, and a repo's `.lite-prompt.toml`, read at the snapshot
(never from the working tree), parsed with tomllib and validated by pydantic (design §13.6).
Its `[code]` table chooses the source files scanned for prompts in code (design §18)."""

import tomllib
from collections.abc import Mapping
from typing import Annotated, Any, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lite_prompt.code import Language
from lite_prompt.errors import validation_problems

CONFIG_PATH = ".lite-prompt.toml"
MAX_CONFIG_BYTES = 64 * 1024

Pattern = Annotated[str, Field(min_length=1, max_length=512, pattern=r"^[^\x00\n]+$")]
Patterns = Annotated[list[Pattern], Field(max_length=200)]
PromptId = Annotated[str, Field(min_length=1, max_length=1024, pattern=r"^[^\x00\n]+$")]
PromptIds = Annotated[list[PromptId], Field(max_length=2000)]

CODE_EXCLUDE = [
    # tests
    "**/test/**",
    "**/tests/**",
    "**/__tests__/**",
    "**/*.Tests/**",
    "**/*Tests.cs",
    "**/test_*.py",
    "**/*_test.py",
    "**/*.test.*",
    "**/*.spec.*",
    # generated
    "**/*.g.cs",
    "**/*.Designer.cs",
    "**/obj/**",
    "**/bin/**",
    # vendored, built, minified
    "**/node_modules/**",
    "**/dist/**",
    "**/build/**",
    "**/vendor/**",
    "**/*.min.js",
    "**/.venv/**",
    # schema migrations
    "**/migrations/**",
    "**/Migrations/**",
]


class CodeConfig(BaseModel):
    """`[code]`: which tracked source files are scanned for prompts in code (design §18.1), and
    the repo's own verdicts by prompt id (§18.2): `confirm` lists a prompt whatever its score,
    `ignore` drops it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = True
    languages: Annotated[list[Language], Field(max_length=4)] = list(get_args(Language))
    include: Patterns = ["**"]
    exclude: Patterns = CODE_EXCLUDE
    confirm: PromptIds = []
    ignore: PromptIds = []

    @model_validator(mode="after")
    def _one_verdict_per_id(self) -> "CodeConfig":
        both = sorted(set(self.confirm) & set(self.ignore))
        if both:
            raise ValueError(f"{len(both)} id(s) in both confirm and ignore")
        return self


class RepoConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # .NET conventions too (2026-12-07): `Prompts/`, Microsoft Prompty files, Semantic Kernel's
    # plugin prompts; globs are case-sensitive, as git paths are
    include: Patterns = ["**/prompts/**", "**/Prompts/**", "**/*.prompty", "**/skprompt.txt"]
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
        ".prompty",
    ]
    tag_pattern: Pattern = "v*"
    code: CodeConfig = CodeConfig()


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
