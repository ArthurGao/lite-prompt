"""Parsers for git's NUL-separated output, on hand-written samples in the shape git 2.55 prints
(captured from real runs: `log --raw -z`, `status --porcelain=v2 -z`)."""

from lite_prompt.git import Change, parse_ls_tree, parse_main_line, parse_status

A = "a" * 40
B = "b" * 40
C = "c" * 40
Z = "0" * 40


def header(sha: str, parents: str, subject: str, author: str = "Prompt Tester") -> str:
    return f"\x1e{sha}\x1f{parents}\x1f2026-01-02T00:00:00Z\x1f{author}\x1f{subject}\x00"


def test_main_line_records_and_changes() -> None:
    raw = (
        header(C, f"{B} {A}", "merge with no change")  # no diff against the first parent
        + header(B, A, "rename")
        + f"\n:100644 100644 {A} {B} R082\x00prompts/old.j2\x00prompts/new.j2\x00"
        + f":100644 100755 {A} {A} M\x00prompts/x.md\x00"
        + header(A, "", "first")
        + f"\n:000000 100644 {Z} {A} A\x00prompts/old.j2\x00"
    )
    commits = parse_main_line(raw)
    assert [(c.sha, c.parents, c.subject) for c in commits] == [
        (C, (B, A), "merge with no change"),
        (B, (A,), "rename"),
        (A, (), "first"),
    ]
    assert commits[0].changes == ()
    assert commits[0].is_merge and not commits[1].is_merge
    assert commits[1].changes == (
        Change("R", "100644", "100644", A, B, "prompts/old.j2", "prompts/new.j2"),
        Change("M", "100644", "100755", A, A, "prompts/x.md", "prompts/x.md"),
    )
    assert commits[2].changes == (
        Change("A", "000000", "100644", Z, A, "prompts/old.j2", "prompts/old.j2"),
    )
    assert commits[1].date == "2026-01-02T00:00:00Z"
    assert commits[1].author == "Prompt Tester"


def test_main_line_odd_text_stays_in_its_field() -> None:
    """A path that looks like a record separator, a subject with the field separator: parsing
    is positional, so neither shifts the fields."""
    raw = (
        header(B, A, "subject \x1f with separator")
        + f"\n:100644 100644 {A} {B} M\x00\x1eprompts/odd.md\x00"
        + header(A, "", "first")
    )
    commits = parse_main_line(raw)
    assert [c.sha for c in commits] == [B, A]
    assert commits[0].subject == "subject \x1f with separator"
    assert commits[0].changes[0].new_path == "\x1eprompts/odd.md"


def test_ls_tree() -> None:
    raw = f"100644 blob {A}\tprompts/a b.md\x00160000 commit {B}\tvendor\x00"
    entries = parse_ls_tree(raw)
    assert [(e.mode, e.type, e.object, e.path) for e in entries] == [
        ("100644", "blob", A, "prompts/a b.md"),
        ("160000", "commit", B, "vendor"),
    ]


def test_status_porcelain_v2() -> None:
    raw = (
        f"1 .M N... 100644 100644 100644 {A} {A} prompts/a.j2\x00"
        f"1 D. N... 100644 000000 000000 {B} {Z} prompts/c.j2\x00"
        f"1 .D N... 100644 100644 000000 {B} {B} prompts/d.j2\x00"
        f"1 M. N... 100644 100644 100644 {A} {B} prompts/staged.j2\x00"
        f"1 A. N... 000000 100644 100644 {Z} {B} prompts/new.j2\x00"
        f"2 R. N... 100644 100644 100644 {A} {A} R100 prompts/moved.j2\x00prompts/orig.j2\x00"
        f"u UU N... 100644 100644 100644 100644 {A} {B} {C} prompts/conflict.j2\x00"
    )
    assert parse_status(raw) == {
        "prompts/a.j2": "modified",
        "prompts/c.j2": "deleted",
        "prompts/d.j2": "deleted",
        "prompts/staged.j2": "modified",
        "prompts/new.j2": "modified",
        "prompts/moved.j2": "modified",
        "prompts/orig.j2": "deleted",
        "prompts/conflict.j2": "modified",
    }
