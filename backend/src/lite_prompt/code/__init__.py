"""Prompts written as strings in code (design §18): the shapes the scanner, the score and the
history share. The scanner (`scanner.py`) turns one source file into candidates; the score
(`score.py`) rates each one; ids and history live with the rest of the history (§18.4)."""

from dataclasses import dataclass
from typing import Literal

Language = Literal["csharp", "python", "typescript", "javascript"]
MIN_LENGTH = 40  # shorter strings are never candidates (log lines, keys, paths)


@dataclass(frozen=True)
class Candidate:
    """One string expression in a source file that might be a prompt (design §18.1)."""

    path: str  # the file, repo-relative
    language: Language
    symbol: (
        str  # the owner: "Namespace.Class.Method.variable", "module.CONSTANT", "module.func.arg"
    )
    line_start: int  # 1-based, inclusive: the lines the string expression spans
    line_end: int
    text: str  # literal text; each interpolation or non-literal part as a {placeholder}
    assembled: bool  # built from parts: concatenation, interpolation, join, StringBuilder
    name: str | None  # the variable / field / constant / parameter / property it is bound to
    sink: str | None  # the call it is passed to, as written ("client.messages.create")
    keyword: str | None  # the keyword argument or object key it sits under ("system", "content")


@dataclass(frozen=True)
class Scored:
    """A candidate's static score and the signals behind it (design §18.2)."""

    value: float  # 0-1
    reasons: tuple[str, ...]


PROMPT_AT = 0.75  # at or above: a prompt, detected "static"
DROP_BELOW = 0.35  # below: not a prompt; in between: uncertain, for the model review (§18.3)
