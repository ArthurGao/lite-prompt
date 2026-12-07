"""Which files are prompts at a snapshot (design §7): tracked regular files matching an include
glob, no exclude glob, and an extension in the list. Listing reads no blob and no size; only the
repo's `.lite-prompt.toml` (at most 64 KB) is read."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import cache, lru_cache
from typing import Literal

from lite_prompt.git import Git, TreeEntry
from lite_prompt.repo_config import (
    CONFIG_PATH,
    DEFAULTS,
    MAX_CONFIG_BYTES,
    RepoConfig,
    parse_repo_config,
    with_overrides,
)

__all__ = ["Discovered", "Prompt", "TreeEntry", "discover", "glob_match", "select_prompts"]

REGULAR_MODES = frozenset({"100644", "100755"})  # not a symlink (120000) or submodule (160000)


@dataclass(frozen=True)
class Prompt:
    path: str
    blob: str


@dataclass(frozen=True)
class Discovered:
    prompts: list[Prompt]  # sorted by path
    config: RepoConfig
    config_source: Literal["default", "repo", "cli"]
    config_error: str | None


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


def _is_prompt(entry: TreeEntry, config: RepoConfig) -> bool:
    if entry.type != "blob" or entry.mode not in REGULAR_MODES:
        return False
    lower = entry.path.lower()
    return (
        any(lower.endswith(ext.lower()) for ext in config.extensions)
        and any(glob_match(p, entry.path) for p in config.include)
        and not any(glob_match(p, entry.path) for p in config.exclude)
    )


def select_prompts(entries: Iterable[TreeEntry], config: RepoConfig) -> list[Prompt]:
    return sorted(
        (Prompt(e.path, e.object) for e in entries if _is_prompt(e, config)),
        key=lambda p: p.path,
    )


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


def discover(git: Git, sha: str, overrides: Mapping[str, object] | None = None) -> Discovered:
    """The prompt set at `sha` (a full sha): the defaults, then the repo's `.lite-prompt.toml`,
    then the command line's `overrides`, key by key; a broken `.lite-prompt.toml` is reported,
    not raised (design §7). Overrides were validated when the command line was read."""
    entries = git.ls_tree(sha)
    config, error = _read_config(git, entries)
    base = config if config is not None else DEFAULTS
    if overrides:
        merged = with_overrides(base, overrides)
        return Discovered(select_prompts(entries, merged), merged, "cli", error)
    if config is None:
        return Discovered(select_prompts(entries, DEFAULTS), DEFAULTS, "default", error)
    return Discovered(select_prompts(entries, config), config, "repo", None)
