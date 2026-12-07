"""The scan cache (history.Scans) is bounded by the candidate text it holds, least recently used
first out, so many versions of large source files cannot grow it without limit."""

import hashlib

from lite_prompt.history import Scans
from tests.fake_scanner import FakeScanner

TEXT = "x" * 1000


def source(n: int) -> bytes:
    return f"PROMPT a.b{n}: {TEXT}\n".encode()


def test_the_least_recently_used_scan_leaves_when_the_text_budget_is_spent() -> None:
    scanner = FakeScanner()
    scans = Scans(scanner, chars=2 * (1000 + 64))  # room for two files' candidates
    scans.of_bytes("a.cs", "b1", source(1))
    scans.of_bytes("a.cs", "b2", source(2))
    scans.of_bytes("a.cs", "b1", source(1))  # a hit: b1 is now the most recently used
    scans.of_bytes("a.cs", "b3", source(3))  # over budget: b2 leaves, not b1
    scans.of_bytes("a.cs", "b1", source(1))
    scans.of_bytes("a.cs", "b2", source(2))
    assert sum(scanner.scans.values()) == 4  # b1, b2, b3 once each, then b2 again
    assert scanner.scans[("a.cs", hashlib.sha1(source(2)).hexdigest())] == 2
