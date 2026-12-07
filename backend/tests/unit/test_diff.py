"""Hand-written diff cases (design §9, §15 P3): exact line numbers, span offsets and counts."""

import time

import pytest

from lite_prompt.contracts import DiffLine, DiffSummary, Hunk, Span
from lite_prompt.diff import TextDiff, diff_texts, tokenize


def _line(
    kind: str,
    left_no: int | None,
    right_no: int | None,
    text: str,
    spans: list[tuple[int, int, str]] | None = None,
    whitespace_only: bool = False,
) -> DiffLine:
    return DiffLine.model_validate(
        {
            "kind": kind,
            "left_no": left_no,
            "right_no": right_no,
            "text": text,
            "spans": None
            if spans is None
            else [Span.model_validate({"start": s, "end": e, "kind": k}) for s, e, k in spans],
            "whitespace_only": whitespace_only,
        }
    )


def _summary(
    added: int = 0, removed: int = 0, changed: int = 0, w_added: int = 0, w_removed: int = 0
) -> DiffSummary:
    return DiffSummary(
        lines_added=added,
        lines_removed=removed,
        lines_changed=changed,
        words_added=w_added,
        words_removed=w_removed,
    )


# --- tokens


def test_tokenize_splits_cjk_per_character_and_keeps_words_whole() -> None:
    assert tokenize("Use GPT-4o 模型，ひらがな한국 foo_bar \t\n") == [
        "Use",
        " ",
        "GPT",
        "-",
        "4o",
        " ",
        "模",
        "型",
        "，",
        "ひ",
        "ら",
        "が",
        "な",
        "한",
        "국",
        " ",
        "foo_bar",
        " \t",
        "\n",
    ]


def test_tokenize_round_trips() -> None:
    text = "a  b\n\n请回答。x_y\r\n"
    assert "".join(tokenize(text)) == text


# --- hand-written cases


def test_one_latin_word() -> None:
    d = diff_texts(
        "You are a helpful assistant.\nAnswer briefly.\n",
        "You are a careful assistant.\nAnswer briefly.\n",
    )
    assert d == TextDiff(
        summary=_summary(changed=1, w_added=1, w_removed=1),
        newline_style_changed=False,
        coarse=False,
        inline_skipped=False,
        hunks=[
            Hunk(
                left_start=1,
                left_len=2,
                right_start=1,
                right_len=2,
                lines=[
                    _line(
                        "delete",
                        1,
                        None,
                        "You are a helpful assistant.",
                        [(0, 10, "equal"), (10, 17, "delete"), (17, 28, "equal")],
                    ),
                    _line(
                        "insert",
                        None,
                        1,
                        "You are a careful assistant.",
                        [(0, 10, "equal"), (10, 17, "insert"), (17, 28, "equal")],
                    ),
                    _line("equal", 2, 2, "Answer briefly."),
                ],
            )
        ],
    )


def test_one_chinese_character_in_a_sentence() -> None:
    d = diff_texts("请用中文回答问题。\n", "请用英文回答问题。\n")
    assert d.summary == _summary(changed=1, w_added=1, w_removed=1)
    assert d.hunks[0].lines == [
        _line(
            "delete",
            1,
            None,
            "请用中文回答问题。",
            [(0, 2, "equal"), (2, 3, "delete"), (3, 9, "equal")],
        ),
        _line(
            "insert",
            None,
            1,
            "请用英文回答问题。",
            [(0, 2, "equal"), (2, 3, "insert"), (3, 9, "equal")],
        ),
    ]


def test_whitespace_only_changes_are_flagged_not_hidden() -> None:
    d = diff_texts("a\nfoo bar\nb\n", "a\nfoo  bar\n  \nb\n")
    assert d.summary == _summary(added=1, changed=1)
    assert d.hunks[0].lines == [
        _line("equal", 1, 1, "a"),
        _line(
            "delete",
            2,
            None,
            "foo bar",
            [(0, 3, "equal"), (3, 4, "delete"), (4, 7, "equal")],
            whitespace_only=True,
        ),
        _line(
            "insert",
            None,
            2,
            "foo  bar",
            [(0, 3, "equal"), (3, 5, "insert"), (5, 8, "equal")],
            whitespace_only=True,
        ),
        _line("insert", None, 3, "  ", [(0, 2, "insert")], whitespace_only=True),
        _line("equal", 3, 4, "b"),
    ]


def test_missing_final_newline_shows_as_whitespace_only_change() -> None:
    d = diff_texts("a\n", "a")
    assert d.hunks[0].lines == [
        _line("delete", 1, None, "a", [(0, 1, "equal")], whitespace_only=True),
        _line("insert", None, 1, "a", [(0, 1, "equal")], whitespace_only=True),
    ]
    assert d.summary == _summary(changed=1)


def test_a_non_whitespace_line_change_is_not_whitespace_only() -> None:
    d = diff_texts("x\n", "x.\n")
    assert [line.whitespace_only for line in d.hunks[0].lines] == [False, False]


def test_moved_paragraph_is_a_delete_and_an_insert() -> None:
    left = "intro\n\npara one a\npara one b\n\npara two\n"
    right = "intro\n\npara two\n\npara one a\npara one b\n"
    d = diff_texts(left, right)
    assert d.summary == _summary(added=2, removed=2, w_added=2, w_removed=2)
    assert d.hunks == [
        Hunk(
            left_start=1,
            left_len=6,
            right_start=1,
            right_len=6,
            lines=[
                _line("equal", 1, 1, "intro"),
                _line("insert", None, 2, "", whitespace_only=True),
                _line("insert", None, 3, "para two"),
                _line("equal", 2, 4, ""),
                _line("equal", 3, 5, "para one a"),
                _line("equal", 4, 6, "para one b"),
                _line("delete", 5, None, "", whitespace_only=True),
                _line("delete", 6, None, "para two"),
            ],
        )
    ]


def test_crlf_vs_lf_is_flagged_and_compared_normalised() -> None:
    d = diff_texts("a\r\nb\r\n", "a\nb\n")
    assert d.newline_style_changed is True
    assert d.hunks == []
    assert d.summary == _summary()


def test_crlf_lines_lose_their_carriage_return_in_text() -> None:
    d = diff_texts("a\r\nb\r\n", "a\r\nc\r\n")
    assert d.newline_style_changed is False
    assert [(line.kind, line.text) for line in d.hunks[0].lines] == [
        ("equal", "a"),
        ("delete", "b"),
        ("insert", "c"),
    ]


def test_same_newline_style_is_not_flagged() -> None:
    assert diff_texts("a\n", "b\n").newline_style_changed is False
    assert diff_texts("", "a\r\n").newline_style_changed is False


def test_empty_left_side() -> None:
    d = diff_texts("", "one two\n三\n")
    assert d.summary == _summary(added=2, w_added=3)
    assert d.hunks == [
        Hunk(
            left_start=0,
            left_len=0,
            right_start=1,
            right_len=2,
            lines=[_line("insert", None, 1, "one two"), _line("insert", None, 2, "三")],
        )
    ]


def test_empty_right_side() -> None:
    d = diff_texts("x\n", "")
    assert d.summary == _summary(removed=1, w_removed=1)
    assert d.hunks == [
        Hunk(
            left_start=1,
            left_len=1,
            right_start=0,
            right_len=0,
            lines=[_line("delete", 1, None, "x")],
        )
    ]


def test_both_empty() -> None:
    assert diff_texts("", "", context=-1) == TextDiff(
        summary=_summary(),
        newline_style_changed=False,
        coarse=False,
        inline_skipped=False,
        hunks=[],
    )


def test_unequal_replace_has_no_inline_spans() -> None:
    d = diff_texts("alpha beta gamma delta\n", "xyz\n")
    assert d.inline_skipped is False
    assert d.hunks[0].lines == [
        _line("delete", 1, None, "alpha beta gamma delta"),
        _line("insert", None, 1, "xyz"),
    ]
    assert d.summary == _summary(added=1, removed=1, w_added=1, w_removed=4)


def test_replace_block_spans_map_to_each_line() -> None:
    d = diff_texts("keep\nred fish\nblue fish\n", "keep\nred cat\nblue fish\nnew\n")
    lines = d.hunks[0].lines
    assert lines == [
        _line("equal", 1, 1, "keep"),
        _line("delete", 2, None, "red fish", [(0, 4, "equal"), (4, 8, "delete")]),
        _line("insert", None, 2, "red cat", [(0, 4, "equal"), (4, 7, "insert")]),
        _line("equal", 3, 3, "blue fish"),
        _line("insert", None, 4, "new"),
    ]
    assert d.summary == _summary(added=1, changed=1, w_added=2, w_removed=1)


def test_replace_block_with_unequal_line_counts() -> None:
    d = diff_texts("one two\n", "one three\nfour\n")
    assert d.hunks[0].lines == [
        _line("delete", 1, None, "one two", [(0, 4, "equal"), (4, 7, "delete")]),
        _line("insert", None, 1, "one three", [(0, 4, "equal"), (4, 9, "insert")]),
        _line("insert", None, 2, "four", [(0, 4, "insert")]),
    ]
    assert d.summary == _summary(added=1, changed=1, w_added=2, w_removed=1)


def test_whitespace_only_is_judged_per_line_inside_a_replace_block() -> None:
    d = diff_texts("x\nfoo bar\n", "x.\nfoo  bar\n")
    assert [(line.text, line.whitespace_only) for line in d.hunks[0].lines] == [
        ("x", False),
        ("foo bar", True),
        ("x.", False),
        ("foo  bar", True),
    ]


# --- hunks and context


def _numbered(n: int, changed: dict[int, str] | None = None) -> str:
    changed = changed or {}
    return "".join(changed.get(i, f"line {i}") + "\n" for i in range(1, n + 1))


def test_context_lines_bound_each_hunk() -> None:
    d = diff_texts(_numbered(20), _numbered(20, {5: "five", 15: "fifteen"}), context=1)
    assert [(h.left_start, h.left_len, h.right_start, h.right_len) for h in d.hunks] == [
        (4, 3, 4, 3),
        (14, 3, 14, 3),
    ]
    assert [(line.kind, line.left_no, line.right_no) for line in d.hunks[1].lines] == [
        ("equal", 14, 14),
        ("delete", 15, None),
        ("insert", None, 15),
        ("equal", 16, 16),
    ]


def test_default_context_is_three() -> None:
    d = diff_texts(_numbered(20), _numbered(20, {10: "ten"}))
    assert [(h.left_start, h.left_len) for h in d.hunks] == [(7, 7)]


def test_full_file_context() -> None:
    d = diff_texts(_numbered(20), _numbered(20, {10: "ten"}), context=-1)
    assert [(h.left_start, h.left_len, h.right_start, h.right_len) for h in d.hunks] == [
        (1, 20, 1, 20)
    ]
    assert len(d.hunks[0].lines) == 21


def test_full_file_context_of_identical_files_is_one_equal_hunk() -> None:
    d = diff_texts("a\nb\n", "a\nb\n", context=-1)
    assert d.hunks == [
        Hunk(
            left_start=1,
            left_len=2,
            right_start=1,
            right_len=2,
            lines=[_line("equal", 1, 1, "a"), _line("equal", 2, 2, "b")],
        )
    ]
    assert diff_texts("a\n", "a\n").hunks == []


def test_context_below_minus_one_is_rejected() -> None:
    with pytest.raises(ValueError, match="context"):
        diff_texts("a", "b", context=-2)


# --- bounds


def test_large_replace_block_skips_inline_spans() -> None:
    left = "".join(f"line {i}\n" for i in range(2001))
    right = "".join(f"line {i}!\n" for i in range(2001))
    d = diff_texts(left, right)
    assert d.inline_skipped is True
    changed = [line for line in d.hunks[0].lines if line.kind != "equal"]
    assert len(changed) == 4002
    assert all(line.spans is None for line in changed)
    assert d.summary.lines_changed == 2001


def test_replace_block_at_the_line_bound_keeps_inline_spans() -> None:
    left = "".join(f"line {i}\n" for i in range(2000))
    right = "".join(f"line {i}!\n" for i in range(2000))
    d = diff_texts(left, right)
    assert d.inline_skipped is False
    assert d.hunks[0].lines[0].spans == [Span(start=0, end=6, kind="equal")]


def test_replace_block_over_the_token_bound_skips_inline_spans() -> None:
    d = diff_texts("a " * 25_001 + "\n", "b " * 25_001 + "\n")
    assert d.inline_skipped is True
    assert all(line.spans is None for line in d.hunks[0].lines)


def test_repetitive_near_one_megabyte_inputs_are_coarse_and_fast() -> None:
    filler = "The assistant must answer using only the provided sources and cite them. " * 1
    filler = filler.ljust(95, ".")
    left_lines = [filler] * 10_000
    right_lines = list(left_lines)
    edited = range(500, 10_000, 1_000)
    for i in edited:
        right_lines[i] = f"edited line {i}"
    left = "\n".join(left_lines) + "\n"
    right = "\n".join(right_lines) + "\n"
    assert len(left) > 950_000

    started = time.perf_counter()
    d = diff_texts(left, right)
    elapsed = time.perf_counter() - started

    assert elapsed < 2.0
    assert d.coarse is True
    inserted = {line.text for h in d.hunks for line in h.lines if line.kind == "insert"}
    assert {f"edited line {i}" for i in edited} <= inserted


def test_line_pass_is_exact_at_five_thousand_lines() -> None:
    left = _numbered(5_000)
    d = diff_texts(left, _numbered(5_000, {2_500: "changed"}))
    assert d.coarse is False
    assert d.summary.lines_changed == 1


def _covers_both_sides(d: TextDiff, left_lines: int, right_lines: int) -> bool:
    lefts = [line.left_no for h in d.hunks for line in h.lines if line.left_no is not None]
    rights = [line.right_no for h in d.hunks for line in h.lines if line.right_no is not None]
    return lefts == list(range(1, left_lines + 1)) and rights == list(range(1, right_lines + 1))


def test_repetitive_lines_under_the_line_limit_do_not_go_quadratic() -> None:
    # autojunk=False costs (occurrences in a) x (occurrences in b) per recursion level here.
    started = time.perf_counter()
    d = diff_texts("x\n" * 800, "x\ny\n" * 400, context=-1)
    assert time.perf_counter() - started < 1.0
    assert d.coarse is True
    assert _covers_both_sides(d, 800, 800)


def test_repetitive_tokens_in_a_replace_block_do_not_go_quadratic() -> None:
    started = time.perf_counter()
    d = diff_texts("a " * 1_000 + "\n", "a b " * 500 + "\n")
    assert time.perf_counter() - started < 1.0
    assert d.inline_skipped is False


def test_shuffled_lines_that_autojunk_cannot_prune_stay_bounded() -> None:
    # 120 distinct lines in two different orders: no line reaches autojunk's 1% popularity.
    pool = [f"line {i}" for i in range(120)]
    left = "".join(pool[(i * 7) % 120] + "\n" for i in range(50_000))
    right = "".join(pool[(i * 11 + i // 120) % 120] + "\n" for i in range(50_000))
    started = time.perf_counter()
    d = diff_texts(left, right, context=-1)
    assert time.perf_counter() - started < 2.0
    assert d.coarse is True
    assert _covers_both_sides(d, 50_000, 50_000)


def test_many_small_line_matches_stay_bounded() -> None:
    # Every other line changed: each match is one line, so SequenceMatcher recurses once per
    # line and rescans the remaining range each time, autojunk or not.
    left = "".join(f"line {i}\n" for i in range(20_000))
    right = "".join(f"line {i}\n" if i % 2 else f"edit {i}\n" for i in range(20_000))
    started = time.perf_counter()
    d = diff_texts(left, right, context=-1)
    assert time.perf_counter() - started < 2.0
    assert d.coarse is True
    assert _covers_both_sides(d, 20_000, 20_000)


def test_many_small_token_matches_stay_bounded() -> None:
    left = "".join(f"{i} " + "w " * 11 + "\n" for i in range(1_800))
    right = "".join(f"{i}! " + "w " * 11 + "\n" for i in range(1_800))
    started = time.perf_counter()
    d = diff_texts(left, right)
    assert time.perf_counter() - started < 2.0
    assert _covers_both_sides(d, 1_800, 1_800)
