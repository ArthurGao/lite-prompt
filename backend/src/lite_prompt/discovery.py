"""Which files are prompts at a snapshot (design §7): tracked regular files matching an include
glob, no exclude glob, and an extension in the list. Listing reads no blob and no size; only the
repo's `.lite-prompt.toml` (at most 64 KB) is read. The source files to scan for prompts in code
(design §18.1) are chosen here too, by the `[code]` rules; reading them is the history's job."""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from functools import cache, lru_cache
from typing import Literal

from lite_prompt.code import Language
from lite_prompt.git import Git, TreeEntry
from lite_prompt.repo_config import (
    CONFIG_PATH,
    DEFAULTS,
    MAX_CONFIG_BYTES,
    CodeConfig,
    RepoConfig,
    parse_repo_config,
    with_overrides,
)

__all__ = [
    "CodeFile",
    "Discovered",
    "LanguageOf",
    "Prompt",
    "TreeEntry",
    "discover",
    "glob_match",
    "select_code_files",
    "select_prompts",
]

LanguageOf = Callable[[str], Language | None]

REGULAR_MODES = frozenset({"100644", "100755"})  # not a symlink (120000) or submodule (160000)
# Source files scanned for prompts in code per snapshot, any repo (design §19.2): over it, none
# is read or scanned and the prompt list says so; prompt files are listed as always.
MAX_SOURCE_FILES = 5_000


@dataclass(frozen=True)
class Prompt:
    path: str
    blob: str


@dataclass(frozen=True)
class CodeFile:
    """A source file the `[code]` rules select: scanned for prompts in code (design §18.1)."""

    path: str
    blob: str
    language: Language


@dataclass(frozen=True)
class Discovered:
    prompts: list[Prompt]  # sorted by path
    config: RepoConfig
    config_source: Literal["default", "repo", "cli"]
    config_error: str | None
    code_files: list[CodeFile] = field(default_factory=list)  # sorted by path


@lru_cache(maxsize=1024)
def _segments(pattern: str) -> tuple[str, ...]:
    return tuple(pattern.strip("/").split("/"))


def glob_match(pattern: str, path: str) -> bool:
    """Match a `/`-separated path against a glob: `*`, `?` and `[…]` stay inside one segment;
    a `**` segment matches any number of segments — zero when leading or inner, at least one
    when trailing (`prompts/**` is what lies under prompts/, not prompts itself). Case-sensitive,
    as git paths are."""
    pat = _segments(pattern)
    parts = path.split("/")

    @cache
    def match(i: int, j: int) -> bool:
        if i == len(pat):
            return j == len(parts)
        if pat[i] == "**":
            if i == len(pat) - 1:
                return j < len(parts)
            return any(match(i + 1, k) for k in range(j, len(parts) + 1))
        return j < len(parts) and fnmatchcase(parts[j], pat[i]) and match(i + 1, j + 1)

    return match(0, 0)


def _selected(entry: TreeEntry, include: Iterable[str], exclude: Iterable[str]) -> bool:
    """A tracked regular file under an include glob and no exclude glob."""
    return (
        entry.type == "blob"
        and entry.mode in REGULAR_MODES
        and any(glob_match(p, entry.path) for p in include)
        and not any(glob_match(p, entry.path) for p in exclude)
    )


def _is_prompt(entry: TreeEntry, config: RepoConfig) -> bool:
    lower = entry.path.lower()
    return any(lower.endswith(ext.lower()) for ext in config.extensions) and _selected(
        entry, config.include, config.exclude
    )


def select_prompts(entries: Iterable[TreeEntry], config: RepoConfig) -> list[Prompt]:
    return sorted(
        (Prompt(e.path, e.object) for e in entries if _is_prompt(e, config)),
        key=lambda p: p.path,
    )


def select_code_files(
    entries: Iterable[TreeEntry], code: CodeConfig, language_of: LanguageOf
) -> list[CodeFile]:
    """The tracked regular files `[code]` selects: enabled, a language the scanner reads and the
    rules allow, an include glob and no exclude glob. Reads nothing (sizes are checked when a
    file is read for scanning)."""
    if not code.enabled:
        return []
    allowed = set(code.languages)
    files = []
    for e in entries:
        language = language_of(e.path)
        if language in allowed and _selected(e, code.include, code.exclude):
            assert language is not None
            files.append(CodeFile(e.path, e.object, language))
    return sorted(files, key=lambda f: f.path)


def _read_config(git: Git, entries: list[TreeEntry]) -> tuple[RepoConfig | None, str | None]:
    """The repo's own rules: (config, None), (None, error), or (None, None) when it has none."""
    entry = next((e for e in entries if e.path == CONFIG_PATH), None)
    if entry is None:
        return None, None
    if entry.type != "blob" or entry.mode not in REGULAR_MODES:
        return None, f"{CONFIG_PATH}: not a regular file"
    raw = git.read_blob(entry.object, MAX_CONFIG_BYTES)
    if raw is None:
        return None, f"{CONFIG_PATH}: larger than {MAX_CONFIG_BYTES // 1024} KB"
    try:
        return parse_repo_config(raw), None
    except ValueError as exc:
        return None, f"{CONFIG_PATH}: {exc}"


def discover(
    git: Git,
    sha: str,
    overrides: Mapping[str, object] | None = None,
    language_of: LanguageOf | None = None,
) -> Discovered:
    """The prompt set at `sha` (a full sha): the defaults, then the repo's `.lite-prompt.toml`,
    then the command line's `overrides`, key by key; a broken `.lite-prompt.toml` is reported,
    not raised (design §7). Overrides were validated when the command line was read.
    `language_of`: the scanner's file → language; None selects no source files."""
    entries = git.ls_tree(sha)
    config, error = _read_config(git, entries)
    base = config if config is not None else DEFAULTS
    source: Literal["default", "repo", "cli"] = "default" if config is None else "repo"
    if overrides:
        base, source = with_overrides(base, overrides), "cli"
    code = select_code_files(entries, base.code, language_of) if language_of else []
    problems = [error] if error is not None and source != "repo" else []
    if len(code) > MAX_SOURCE_FILES:
        problems.append(
            f"{len(code)} source files match [code], over the limit of {MAX_SOURCE_FILES}: "
            "prompts in code are not listed (narrow [code] include in .lite-prompt.toml)"
        )
        code = []
    return Discovered(
        select_prompts(entries, base), base, source, "; ".join(problems) or None, code
    )
