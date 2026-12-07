"""Line diff with word-level spans (design §9). Pure: no git, no I/O.

Lines are compared with their terminator, so a missing final newline shows as a (whitespace-only)
change; `DiffLine.text` never contains it. `\\r\\n` is normalised to `\\n` before comparing and a
change of newline style is reported as a flag, not as changed lines.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import Match, SequenceMatcher
from typing import Literal

from lite_prompt.contracts import DiffLine, DiffSummary, Hunk, Span

EXACT_LINE_LIMIT = 5_000
"""Above this many lines on either side the line pass uses autojunk (`coarse`)."""
INLINE_LINE_LIMIT = 2_000
INLINE_TOKEN_LIMIT = 50_000
"""A replace block over either limit (on either side) gets no word-level spans."""
WORK_BUDGET = 12_000_000
"""Work units one `diff_texts` call may spend in SequenceMatcher (about 1 s on the dev machine).
Its cost is not bounded by the size limits: each recursion step scans its whole range plus every
equal (a, b) element pair in it, so repetitive input (blank lines, spaces) or many small matches
are quadratic. Each pass first tries autojunk=False (on at most half of what is left), then
autojunk=True (the line pass is then `coarse`), then gives up aligning: common prefix and suffix,
one replace block between them (for the word pass, `inline_skipped`)."""
MIN_SIMILARITY = 0.3
"""A replace block whose token similarity is below this is shown as plain delete + insert."""

_CJK = (
    "\u1100-\u11ff"  # Hangul Jamo
    "\u3005-\u3007"  # ideographic iteration mark, closing mark, number zero
    "\u3040-\u30ff"  # Hiragana, Katakana
    "\u3130-\u318f"  # Hangul Compatibility Jamo
    "\u31f0-\u31ff"  # Katakana Phonetic Extensions
    "\u3400-\u4dbf"  # CJK Extension A
    "\u4e00-\u9fff"  # CJK Unified Ideographs
    "\ua960-\ua97f"  # Hangul Jamo Extended-A
    "\uac00-\ud7ff"  # Hangul Syllables, Hangul Jamo Extended-B
    "\uf900-\ufaff"  # CJK Compatibility Ideographs
    "\uff66-\uff9f"  # halfwidth Katakana
    "\U00020000-\U0003ffff"  # CJK Extension B and later, supplementary ideographs
)
_TOKEN = re.compile(rf"\n|[{_CJK}]|(?:(?![{_CJK}])\w)+|[^\S\n]+|.", re.DOTALL)
_SPACE = re.compile(r"\s+")

Kind = Literal["equal", "delete", "insert"]
Tag = Literal["equal", "replace", "delete", "insert"]
Opcode = tuple[Tag, int, int, int, int]
Alignment = Literal["exact", "junk", "none"]


@dataclass(frozen=True)
class TextDiff:
    summary: DiffSummary
    newline_style_changed: bool
    coarse: bool
    inline_skipped: bool
    hunks: list[Hunk]


def tokenize(text: str) -> list[str]:
    """Word tokens: each CJK ideograph / kana / hangul alone, other `\\w` runs, whitespace runs
    (a newline always alone), any other character alone. Joining the tokens gives the text back."""
    return _TOKEN.findall(text)


def _is_word(token: str) -> bool:
    return not token.isspace()


def _newline_style(text: str) -> tuple[bool, bool] | None:
    """(has CRLF, has bare LF), or None for text without line breaks."""
    lf = text.count("\n")
    if lf == 0:
        return None
    crlf = text.count("\r\n")
    return crlf > 0, lf > crlf


def split_lines(text: str) -> list[str]:
    """Lines with their `\\n` terminator (the last one may lack it). Only `\\n` ends a line, as
    in git: str.splitlines would also split on \\v, \\f, \\x85, \\u2028 and others."""
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _display(line: str) -> str:
    return line[:-1] if line.endswith("\n") else line


class _TooCostly(Exception):
    pass


class _Budget:
    def __init__(self, units: int) -> None:
        self.left = units


class _MeteredMatcher(SequenceMatcher[str]):
    """A SequenceMatcher that stops (`_TooCostly`) once its matching would exceed `limit` work
    units: per find_longest_match call, the range scanned plus the (a, b) pairs it visits."""

    def __init__(self, a: Sequence[str], b: Sequence[str], *, autojunk: bool, limit: int) -> None:
        super().__init__(None, a, b, autojunk=autojunk)
        counts = Counter(b)
        # SequenceMatcher's autojunk rule: in a b of 200 or more, an element with more than
        # len(b) // 100 + 1 occurrences is "popular" and never visited.
        popular = len(b) // 100 + 1 if autojunk and len(b) >= 200 else len(b)
        self._prefix = [0]
        for x in a:
            pairs = counts[x] if counts[x] <= popular else 0
            self._prefix.append(self._prefix[-1] + 1 + pairs)
        self.spent = 0
        self._limit = limit

    def find_longest_match(
        self, alo: int = 0, ahi: int | None = None, blo: int = 0, bhi: int | None = None
    ) -> Match:
        end = len(self._prefix) - 1 if ahi is None else ahi
        cost = self._prefix[end] - self._prefix[alo] + 1
        if self.spent + cost > self._limit:
            raise _TooCostly  # charged only for the work done
        self.spent += cost
        return super().find_longest_match(alo, ahi, blo, bhi)


def _align(
    a: Sequence[str], b: Sequence[str], *, exact: bool, budget: _Budget
) -> tuple[list[Opcode], Alignment]:
    """Opcodes for a against b, with the best alignment the work budget allows."""
    attempts: list[tuple[bool, int, Alignment]] = [(True, budget.left, "junk")]
    if exact:
        attempts.insert(0, (False, budget.left // 2, "exact"))
    for autojunk, limit, alignment in attempts:
        matcher = _MeteredMatcher(a, b, autojunk=autojunk, limit=min(limit, budget.left))
        try:
            return matcher.get_opcodes(), alignment
        except _TooCostly:
            pass
        finally:
            budget.left = max(0, budget.left - matcher.spent)
    return _unaligned(a, b), "none"


def _unaligned(a: Sequence[str], b: Sequence[str]) -> list[Opcode]:
    """Common prefix and suffix as equal, everything between them as one block."""
    n, m = len(a), len(b)
    head = 0
    while head < min(n, m) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(n, m) - head and a[n - 1 - tail] == b[m - 1 - tail]:
        tail += 1
    opcodes: list[Opcode] = []
    if head:
        opcodes.append(("equal", 0, head, 0, head))
    i2, j2 = n - tail, m - tail
    if head < i2 and head < j2:
        opcodes.append(("replace", head, i2, head, j2))
    elif head < i2:
        opcodes.append(("delete", head, i2, head, head))
    elif head < j2:
        opcodes.append(("insert", head, head, head, j2))
    if tail:
        opcodes.append(("equal", i2, n, j2, m))
    return opcodes


def _grouped(opcodes: list[Opcode], context: int) -> list[list[Opcode]]:
    """Hunks of opcodes with `context` equal lines around changes (difflib's
    SequenceMatcher.get_grouped_opcodes, over opcodes of any alignment)."""
    codes = list(opcodes)
    if not codes:
        return []
    tag, i1, i2, j1, j2 = codes[0]
    if tag == "equal":
        codes[0] = tag, max(i1, i2 - context), i2, max(j1, j2 - context), j2
    tag, i1, i2, j1, j2 = codes[-1]
    if tag == "equal":
        codes[-1] = tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context)
    groups: list[list[Opcode]] = []
    group: list[Opcode] = []
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal" and i2 - i1 > 2 * context:
            group.append((tag, i1, min(i2, i1 + context), j1, min(j2, j1 + context)))
            groups.append(group)
            group = []
            i1, j1 = max(i1, i2 - context), max(j1, j2 - context)
        group.append((tag, i1, i2, j1, j2))
    if group and not (len(group) == 1 and group[0][0] == "equal"):
        groups.append(group)
    return groups


@dataclass
class _Block:
    """The analysis of one replace block: per-line spans and whitespace flags for each side."""

    left_spans: list[list[Span]] | None
    right_spans: list[list[Span]] | None
    left_ws: list[bool]
    right_ws: list[bool]
    similar: bool
    words_removed: int
    words_added: int


class _SideMap:
    """Maps token indexes of one block side to line indexes and character offsets."""

    def __init__(self, tokens: list[str]) -> None:
        self.line: list[int] = []
        self.col: list[int] = []
        line = col = 0
        for token in tokens:
            self.line.append(line)
            self.col.append(col)
            if token == "\n":
                line += 1
                col = 0
            else:
                col += len(token)
        self.tokens = tokens

    def line_at(self, index: int) -> int:
        """The line an insertion before token `index` belongs to."""
        if index > 0 and self.tokens[index - 1] != "\n":
            return self.line[index - 1]
        if index < len(self.tokens):
            return self.line[index]
        return self.line[-1]


def _blank(line: str) -> bool:
    return not line.strip()


def _analyse_block(left: list[str], right: list[str], budget: _Budget) -> tuple[_Block, bool]:
    """Word-level pass over one replace block; returns (block, inline_skipped)."""
    left_text, right_text = "".join(left), "".join(right)
    ws_equal = _SPACE.sub("", left_text) == _SPACE.sub("", right_text)
    a, b = tokenize(left_text), tokenize(right_text)
    words_removed = sum(map(_is_word, a))
    words_added = sum(map(_is_word, b))

    def plain(similar: bool) -> _Block:
        return _Block(
            left_spans=None,
            right_spans=None,
            left_ws=[ws_equal or _blank(_display(line)) for line in left],
            right_ws=[ws_equal or _blank(_display(line)) for line in right],
            similar=similar,
            words_removed=words_removed,
            words_added=words_added,
        )

    too_big = max(len(left), len(right)) > INLINE_LINE_LIMIT
    if too_big or max(len(a), len(b)) > INLINE_TOKEN_LIMIT:
        return plain(similar=True), True

    opcodes, alignment = _align(a, b, exact=True, budget=budget)
    if alignment == "none":
        return plain(similar=True), True
    matched = sum(i2 - i1 for tag, i1, i2, _, _ in opcodes if tag == "equal")
    if a or b:
        ratio = 2.0 * matched / (len(a) + len(b))
        if ratio < MIN_SIMILARITY:
            return plain(similar=False), False

    amap, bmap = _SideMap(a), _SideMap(b)
    left_spans: list[list[Span]] = [[] for _ in left]
    right_spans: list[list[Span]] = [[] for _ in right]
    left_sig = [False] * len(left)
    right_sig = [False] * len(right)
    removed = added = 0
    for tag, i1, i2, j1, j2 in opcodes:
        equal = tag == "equal"
        _add_spans(left_spans, amap, i1, i2, "equal" if equal else "delete")
        _add_spans(right_spans, bmap, j1, j2, "equal" if equal else "insert")
        if equal:
            continue
        words_out = sum(map(_is_word, a[i1:i2]))
        words_in = sum(map(_is_word, b[j1:j2]))
        removed += words_out
        added += words_in
        if words_out or words_in:  # not a whitespace-only edit: both sides' lines changed
            _mark(left_sig, amap, i1, i2)
            _mark(right_sig, bmap, j1, j2)
    block = _Block(
        left_spans=left_spans,
        right_spans=right_spans,
        left_ws=[ws_equal or not sig for sig in left_sig],
        right_ws=[ws_equal or not sig for sig in right_sig],
        similar=True,
        words_removed=removed,
        words_added=added,
    )
    return block, False


def _add_spans(spans: list[list[Span]], side: _SideMap, start: int, end: int, kind: Kind) -> None:
    for index in range(start, end):
        token = side.tokens[index]
        if token == "\n":
            continue
        line_spans = spans[side.line[index]]
        col = side.col[index]
        last = line_spans[-1] if line_spans else None
        if last is not None and last.kind == kind and last.end == col:
            line_spans[-1] = Span(start=last.start, end=col + len(token), kind=kind)
        else:
            line_spans.append(Span(start=col, end=col + len(token), kind=kind))


def _mark(flags: list[bool], side: _SideMap, start: int, end: int) -> None:
    if start == end:
        flags[side.line_at(start)] = True
        return
    for index in range(start, end):
        flags[side.line[index]] = True


def diff_texts(left: str, right: str, *, context: int = 3) -> TextDiff:
    """Diff two texts (design §9). `context` lines around each hunk; -1 returns the whole file.

    Summary: a replace block pairs its lines as changed (the surplus counts as added / removed)
    unless its token similarity is below MIN_SIMILARITY, when all its lines count as removed and
    added. Words are non-whitespace tokens (see `tokenize`)."""
    if context < -1:
        raise ValueError(f"context must be -1 or more, got {context}")
    left_style, right_style = _newline_style(left), _newline_style(right)
    newline_style_changed = (
        left_style is not None and right_style is not None and left_style != right_style
    )
    a = split_lines(left.replace("\r\n", "\n"))
    b = split_lines(right.replace("\r\n", "\n"))
    budget = _Budget(WORK_BUDGET)
    exact = max(len(a), len(b)) <= EXACT_LINE_LIMIT
    opcodes, alignment = _align(a, b, exact=exact, budget=budget)
    coarse = alignment != "exact"

    added = removed = changed = words_added = words_removed = 0
    inline_skipped = False
    blocks: dict[tuple[int, int], _Block] = {}
    for tag, i1, i2, j1, j2 in opcodes:
        if tag == "insert":
            added += j2 - j1
            words_added += sum(sum(map(_is_word, tokenize(line))) for line in b[j1:j2])
        elif tag == "delete":
            removed += i2 - i1
            words_removed += sum(sum(map(_is_word, tokenize(line))) for line in a[i1:i2])
        elif tag == "replace":
            block, skipped = _analyse_block(a[i1:i2], b[j1:j2], budget)
            blocks[(i1, j1)] = block
            inline_skipped = inline_skipped or skipped
            words_added += block.words_added
            words_removed += block.words_removed
            n, m = i2 - i1, j2 - j1
            pairs = min(n, m) if block.similar else 0
            changed += pairs
            removed += n - pairs
            added += m - pairs

    if context == -1:
        groups = [opcodes] if a or b else []
    else:
        groups = _grouped(opcodes, context)
    hunks = [_hunk(group, a, b, blocks) for group in groups]
    return TextDiff(
        summary=DiffSummary(
            lines_added=added,
            lines_removed=removed,
            lines_changed=changed,
            words_added=words_added,
            words_removed=words_removed,
        ),
        newline_style_changed=newline_style_changed,
        coarse=coarse,
        inline_skipped=inline_skipped,
        hunks=hunks,
    )


def _start(first: int, length: int) -> int:
    """1-based start line; for an empty range the line before it (0 at the top), as in git."""
    return first + 1 if length else first


def _hunk(
    group: list[Opcode],
    a: list[str],
    b: list[str],
    blocks: dict[tuple[int, int], _Block],
) -> Hunk:
    i1, j1 = group[0][1], group[0][3]
    i2, j2 = group[-1][2], group[-1][4]
    lines: list[DiffLine] = []
    for tag, ai, aj, bi, bj in group:
        if tag == "equal":
            lines.extend(
                DiffLine(
                    kind="equal",
                    left_no=ai + k + 1,
                    right_no=bi + k + 1,
                    text=_display(a[ai + k]),
                    spans=None,
                    whitespace_only=False,
                )
                for k in range(aj - ai)
            )
            continue
        block = blocks.get((ai, bi))
        for k in range(aj - ai):
            text = _display(a[ai + k])
            lines.append(
                DiffLine(
                    kind="delete",
                    left_no=ai + k + 1,
                    right_no=None,
                    text=text,
                    spans=block.left_spans[k] if block and block.left_spans else None,
                    whitespace_only=block.left_ws[k] if block else _blank(text),
                )
            )
        for k in range(bj - bi):
            text = _display(b[bi + k])
            lines.append(
                DiffLine(
                    kind="insert",
                    left_no=None,
                    right_no=bi + k + 1,
                    text=text,
                    spans=block.right_spans[k] if block and block.right_spans else None,
                    whitespace_only=block.right_ws[k] if block else _blank(text),
                )
            )
    return Hunk(
        left_start=_start(i1, i2 - i1),
        left_len=i2 - i1,
        right_start=_start(j1, j2 - j1),
        right_len=j2 - j1,
        lines=lines,
    )
