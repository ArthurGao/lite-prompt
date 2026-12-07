"""Who a prompt in code is (design §18.4) and whether it is listed (§18.2). Pure, except that the
default scanner is imported on first use.

A candidate's key within its file is `(symbol, n)`: `n` numbers the candidates one symbol holds,
in source order, and is None when the symbol holds one. Its id is `path#symbol`, plus `@n`. When a
second candidate appears in a symbol, the first one's key changes from `(s, None)` to `(s, 1)`;
`find` treats the two as the same prompt, so its history does not break there.
"""

from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from typing import Literal, Protocol

from lite_prompt.code import DROP_BELOW, PROMPT_AT, Candidate, Language, Scored

Key = tuple[str, int | None]
Keyed = Mapping[Key, Candidate]
DetectedBy = Literal["static", "config", "uncertain"]


class Scanner(Protocol):
    """What the history needs of the scanner (design §18.1)."""

    def language_of(self, path: str) -> Language | None: ...

    def scan(self, path: str, source: bytes) -> list[Candidate]: ...


class DefaultScanner:
    """The tree-sitter scanner, `lite_prompt.code.scanner`, imported on first use (its parsers
    load only when a repo has source files to scan)."""

    def language_of(self, path: str) -> Language | None:
        from lite_prompt.code import scanner

        return scanner.language_of(path)

    def scan(self, path: str, source: bytes) -> list[Candidate]:
        from lite_prompt.code import scanner

        return scanner.scan(path, source)


def keyed(candidates: Iterable[Candidate]) -> dict[Key, Candidate]:
    """Every candidate of one file by its key, numbering a symbol's candidates in source order."""
    ordered = sorted(candidates, key=lambda c: (c.line_start, c.line_end))
    counts: dict[str, int] = {}
    for c in ordered:
        counts[c.symbol] = counts.get(c.symbol, 0) + 1
    seen: dict[str, int] = {}
    out: dict[Key, Candidate] = {}
    for c in ordered:
        if counts[c.symbol] == 1:
            out[(c.symbol, None)] = c
        else:
            seen[c.symbol] = seen.get(c.symbol, 0) + 1
            out[(c.symbol, seen[c.symbol])] = c
    return out


def find(candidates: Keyed, key: Key) -> tuple[Key, Candidate] | None:
    """The candidate with `key` in another version of the file, `(s, None)` and `(s, 1)` being
    the same prompt; with the key it has there."""
    symbol, n = key
    for k in ((symbol, n), (symbol, 1) if n is None else (symbol, None) if n == 1 else None):
        if k is not None and k in candidates:
            return k, candidates[k]
    return None


def prompt_id(path: str, key: Key) -> str:
    symbol, n = key
    return f"{path}#{symbol}" + (f"@{n}" if n is not None else "")


def parse_id(pid: str) -> tuple[str, Key] | None:
    """`prompt_id` read back: `(path, key)`, or None when `pid` is not a prompt in code's id
    (a prompt file's id is its path, with no `#`)."""
    path, sep, rest = pid.partition("#")
    if not sep or not path or not rest:
        return None
    symbol, at, n = rest.rpartition("@")
    if at and n.isascii() and n.isdigit():  # `@n` numbers from 1
        return (path, (symbol, int(n))) if symbol and n[0] != "0" else None
    return path, (rest, None)


def verdict(
    pid: str, scored: Scored, confirm: AbstractSet[str], ignore: AbstractSet[str]
) -> DetectedBy | None:
    """How a candidate is listed (design §18.2): the repo's `[code]` `confirm` / `ignore`
    first, then the score's band; None when it is not a prompt. The model review (§18.3) is
    P7b: until then the middle band is listed as "uncertain"."""
    if pid in ignore:
        return None
    if pid in confirm:
        return "config"
    if scored.value >= PROMPT_AT:
        return "static"
    if scored.value >= DROP_BELOW:
        return "uncertain"
    return None
