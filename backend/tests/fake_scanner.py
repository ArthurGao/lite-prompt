"""A scanner standing in for tree-sitter (design §18.1) in history and API tests: the scanner is
a boundary of the history, as git is. A source line

    PROMPT <symbol> [sink=<call> keyword=<kw>]: <text>

is one candidate on that line (`\\n` in the text is a newline; the bracket is optional). It
records every (path, content) it scans, so tests can prove a blob is read and scanned once."""

import hashlib
import re
from collections import Counter

from lite_prompt.code import MIN_LENGTH, Candidate, Language

EXTENSIONS: dict[str, Language] = {
    ".cs": "csharp",
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".mjs": "javascript",
}
LINE = re.compile(r"^\s*PROMPT (?P<symbol>\S+)(?: \[(?P<attrs>[^\]]*)\])?: (?P<text>.*)$")


class FakeScanner:
    def __init__(self) -> None:
        self.scans: Counter[tuple[str, str]] = Counter()  # (path, sha1 of the bytes) → times

    def language_of(self, path: str) -> Language | None:
        return next((lang for ext, lang in EXTENSIONS.items() if path.endswith(ext)), None)

    def scan(self, path: str, source: bytes) -> list[Candidate]:
        self.scans[(path, hashlib.sha1(source).hexdigest())] += 1
        language = self.language_of(path)
        assert language is not None, path
        found = []
        for number, line in enumerate(source.decode("utf-8").split("\n"), start=1):
            match = LINE.match(line)
            if match is None:
                continue
            text = match["text"].replace("\\n", "\n")
            if len(text) < MIN_LENGTH:
                continue
            attrs = dict(a.split("=", 1) for a in (match["attrs"] or "").split())
            found.append(
                Candidate(
                    path=path,
                    language=language,
                    symbol=match["symbol"],
                    line_start=number,
                    line_end=number,
                    text=text,
                    assembled=False,
                    name=match["symbol"].rsplit(".", 1)[-1],
                    sink=attrs.get("sink"),
                    keyword=attrs.get("keyword"),
                )
            )
        return found

    def times(self, path: str) -> int:
        """How many scans `path` had, whatever its content."""
        return sum(n for (p, _), n in self.scans.items() if p == path)
