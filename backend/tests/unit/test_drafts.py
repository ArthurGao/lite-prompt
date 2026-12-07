"""Draft path labels and the patch builder (design §21). Pure: no git, no I/O."""

import pytest

from lite_prompt.contracts import MAX_DRAFT_CHARS, check_label
from lite_prompt.drafts import make_patch
from lite_prompt.errors import BadDraft, DraftTooLarge, NotAFile


@pytest.mark.parametrize(
    "path",
    [
        "..",
        "a/../b",
        "../a",
        "/abs",
        "",
        "x" * 256,
        "a\0b",
        "a\\b",
        "a\nb",
        "a\tb",
        "a\rb",
        "a\x1bb",
        "a\x7fb",
        '"quoted"',
        'a"b',
        "a//b",
        "a/",
        "a/./b",
    ],
)
def test_label_rejects(path: str) -> None:
    with pytest.raises(BadDraft):
        check_label(path)


@pytest.mark.parametrize("path", ["prompts/new.txt", "x" * 255, "a/b.c/d", "..hidden/a"])
def test_label_accepts(path: str) -> None:
    assert check_label(path) == path


def test_errors_carry_status_and_code() -> None:
    assert (BadDraft.status, BadDraft.code) == (400, "bad_request")
    assert (DraftTooLarge.status, DraftTooLarge.code) == (400, "draft_too_large")
    assert (NotAFile.status, NotAFile.code) == (400, "not_a_file")
    assert MAX_DRAFT_CHARS == 100_000


def test_patch_edit_headers() -> None:
    patch = make_patch("p/a.txt", "x\ny\n", "x\nz\n")
    assert patch.startswith("diff --git a/p/a.txt b/p/a.txt\n--- a/p/a.txt\n+++ b/p/a.txt\n")
    assert patch.endswith("@@ -1,2 +1,2 @@\n x\n-y\n+z\n")


def test_patch_new_file() -> None:
    patch = make_patch("p/a.txt", None, "one\ntwo\n")
    assert patch == (
        "diff --git a/p/a.txt b/p/a.txt\nnew file mode 100644\n--- /dev/null\n+++ b/p/a.txt\n"
        "@@ -0,0 +1,2 @@\n+one\n+two\n"
    )


def test_patch_no_trailing_newline() -> None:
    patch = make_patch("a.txt", "a", "b")
    marker = "\\ No newline at end of file\n"
    assert patch.endswith(f"@@ -1 +1 @@\n-a\n{marker}+b\n{marker}")


def test_patch_keeps_crlf_bytes() -> None:
    patch = make_patch("a.txt", "a\r\nb\r\n", "a\r\nc\r\n")
    assert patch.endswith("@@ -1,2 +1,2 @@\n a\r\n-b\r\n+c\r\n")


def test_patch_does_not_split_on_unicode_line_breaks() -> None:
    patch = make_patch("a.txt", "a\x0cb\n", "a\x0cc\n")
    assert patch.endswith("@@ -1 +1 @@\n-a\x0cb\n+a\x0cc\n")


def test_patch_unchanged_has_no_hunks() -> None:
    assert "@@" not in make_patch("a.txt", "a\n", "a\n")


def test_patch_unchanged_is_headers_only() -> None:
    assert make_patch("p/a.txt", "a\nb\n", "a\nb\n") == (
        "diff --git a/p/a.txt b/p/a.txt\n--- a/p/a.txt\n+++ b/p/a.txt\n"
    )


def test_patch_from_empty_base() -> None:
    assert make_patch("a.txt", "", "x\ny\n") == (
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -0,0 +1,2 @@\n+x\n+y\n"
    )


def test_patch_to_empty_text() -> None:
    assert make_patch("a.txt", "x\ny\n", "") == (
        "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,2 +0,0 @@\n-x\n-y\n"
    )


def test_patch_new_empty_file() -> None:
    assert make_patch("p/n.txt", None, "") == (
        "diff --git a/p/n.txt b/p/n.txt\nnew file mode 100644\n--- /dev/null\n+++ b/p/n.txt\n"
    )
