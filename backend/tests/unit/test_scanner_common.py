"""Language detection, limits, malformed input, stability and speed of the code scanner
(design §18.1)."""

import time
from collections.abc import Callable

import pytest

from lite_prompt.code import Language
from lite_prompt.code.scanner import MAX_SOURCE_BYTES, language_of, scan


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("src/Service.cs", "csharp"),
        ("app/prompts.py", "python"),
        ("src/llm.ts", "typescript"),
        ("src/App.tsx", "typescript"),
        ("src/a.mts", "typescript"),
        ("src/a.cts", "typescript"),
        ("src/a.js", "javascript"),
        ("src/A.jsx", "javascript"),
        ("src/a.mjs", "javascript"),
        ("src/a.cjs", "javascript"),
        ("src/UPPER.CS", "csharp"),
        ("README.md", None),
        ("prompts/system.txt", None),
        ("Makefile", None),
        ("src/a.d.ts.map", None),
    ],
)
def test_language_of(path: str, language: Language | None) -> None:
    assert language_of(path) == language


LONG = "You are a helpful assistant who answers in one short sentence."


def test_unknown_extension_returns_nothing() -> None:
    assert scan("notes.md", f'x = "{LONG}"'.encode()) == []


def test_files_over_the_limit_are_skipped() -> None:
    line = f'X = "{LONG}"\n'.encode()
    at_limit = line + b"#" * (MAX_SOURCE_BYTES - len(line) - 1) + b"\n"
    assert len(at_limit) == MAX_SOURCE_BYTES
    assert [c.text for c in scan("a.py", at_limit)] == [LONG]
    assert scan("a.py", at_limit + b"\n") == []


def test_syntax_errors_still_yield_what_parses() -> None:
    src = f'PROMPT = "{LONG}"\ndef broken(:\n    pass\nOTHER = "{LONG} Again."\n'.encode()
    assert [(c.symbol, c.line_start) for c in scan("app/x.py", src)] == [
        ("app.x.PROMPT", 1),
        ("app.x.OTHER", 4),
    ]
    cs = f'class C {{ void M( {{ var p = "{LONG}"; }}'.encode()
    assert [c.text for c in scan("C.cs", cs)] == [LONG]


SAMPLES = {
    "a.cs": (
        'namespace N; class C { string P => $"""\n    Hi {x} and {{y}}\n    """; '
        'void M() { var sb = new StringBuilder(); sb.Append(@"a ""b"" c").AppendLine($"{z}"); } }'
    ),
    "a.py": 'X = f"a {b!r:>3} c" "d" + e\nY = """t\\N{BULLET}"""\nZ = "".join(["a", b])\n',
    "a.ts": 'const a = `x ${`y ${z}`}` + "q\\u{1F600}\\ud83d"; const b = ["a", c].join("-");\n',
}


@pytest.mark.parametrize("path", sorted(SAMPLES))
def test_every_truncation_parses_without_error(path: str) -> None:
    """Unterminated literals, half-written interpolations and stray bytes never raise."""
    source = SAMPLES[path].encode()
    for cut in range(len(source) + 1):
        scan(path, source[:cut])
        scan(path, source[:cut] + b"\xff\xfe")


def test_invalid_utf8_is_replaced_not_raised() -> None:
    src = b'X = "' + LONG.encode() + b' \xff\xfe end"\n'
    assert [c.text for c in scan("a.py", src)] == [LONG + " \ufffd\ufffd end"]


def test_byte_order_mark_and_crlf() -> None:
    src = (
        "\ufeffnamespace N;\r\nclass C\r\n{\r\n"
        '    const string R = """\r\n        Line one of the prompt\r\n'
        '        line two of the prompt\r\n        """;\r\n}\r\n'
    ).encode()
    found = scan("C.cs", src)
    assert [(c.symbol, c.line_start, c.line_end, c.text) for c in found] == [
        ("N.C.R", 4, 7, "Line one of the prompt\nline two of the prompt")
    ]


def test_symbols_are_stable_under_unrelated_edits() -> None:
    before = f'class A:\n    def run(self):\n        prompt = "{LONG}"\n'
    after = (
        "import os\n\n\ndef helper():\n    return 1\n\n\n"
        f'class A:\n    """Docs."""\n\n    def other(self):\n        pass\n\n'
        f'    def run(self):\n        x = 1\n        prompt = "{LONG}"\n'
    )
    [old] = scan("m.py", before.encode())
    [new] = scan("m.py", after.encode())
    assert (old.symbol, new.symbol) == ("m.A.run.prompt", "m.A.run.prompt")
    assert (old.line_start, new.line_start) == (3, 16)


def test_one_symbol_can_hold_several_candidates_in_source_order() -> None:
    src = f'def f():\n    p = "{LONG} One."\n    p = "{LONG} Two."\n'.encode()
    assert [(c.symbol, c.text[-4:]) for c in scan("m.py", src)] == [
        ("m.f.p", "One."),
        ("m.f.p", "Two."),
    ]


@pytest.mark.timing
def test_a_5000_line_csharp_file_scans_under_200_ms() -> None:
    method = (
        "    public async Task<string> Ask{i}Async(string user, int n)\n"
        "    {{\n"
        "        var sb = new StringBuilder();\n"
        '        sb.AppendLine("You are a helpful assistant for invoice number {i}.");\n'
        '        sb.Append("Return JSON only.").AppendLine($"User: {{user}} n={{n}}");\n'
        '        var prompt = $"Summarise the text for {{user}} in {{n}} words please.";\n'
        '        var x = n + 1 * 3 - Compute(n, user, "short");\n'
        '        if (x > 3) {{ Log("value too large for the configured limit, retrying"); }}\n'
        "        return await client.GetChatCompletionsAsync(prompt + sb.ToString());\n"
        "    }}\n"
    )
    body = "".join(method.format(i=i) for i in range(500))
    src = ("namespace Acme;\npublic class Svc\n{\n" + body + "}\n").encode()
    assert src.count(b"\n") >= 5000
    scan("Warm.cs", b"class C {}")  # parser and query set-up is a one-off, not per file
    best = min(_timed(lambda: scan("Svc.cs", src)) for _ in range(3))
    found = scan("Svc.cs", src)
    assert len(found) == 1500  # per method: the builder, the prompt and the log line
    assert best < 0.2, f"{best * 1000:.0f} ms"


def _timed(run: Callable[[], object]) -> float:
    start = time.perf_counter()
    run()
    return time.perf_counter() - start
