"""Python shapes for the code scanner (design §18.1, §18.6 P7a)."""

from dataclasses import replace

import pytest

from lite_prompt.code import Candidate
from lite_prompt.code.scanner import scan

PATH = "app/notes.py"


def py(
    symbol: str,
    line: int | tuple[int, int],
    text: str,
    *,
    assembled: bool = False,
    name: str | None = None,
    sink: str | None = None,
    keyword: str | None = None,
    path: str = PATH,
) -> Candidate:
    start, end = (line, line) if isinstance(line, int) else line
    return Candidate(path, "python", symbol, start, end, text, assembled, name, sink, keyword)


NOTES = r'''import textwrap

import anthropic

SUMMARY_SYSTEM = textwrap.dedent("""\
    You are a release-notes writer.
    Use short bullet points and never invent changes.
""")


class ReleaseNotes:
    """Writes release notes from merged pull requests, one section per component."""

    STYLE_GUIDE = (
        "Write in the imperative mood. "
        "Group entries by component and keep each under 80 characters."
    )

    def __init__(self, client: anthropic.Anthropic) -> None:
        self.client = client

    def write(self, prs: list[str], version: str) -> str:
        listing = "\n".join(prs)
        reply = self.client.messages.create(
            model="notes-model",
            max_tokens=1024,
            system=SUMMARY_SYSTEM + "\nAlways end with a one-line summary.\n" + self.STYLE_GUIDE,
            messages=[
                {
                    "role": "user",
                    "content": f"Version {version!r} merged these PRs:\n{listing}\nWrite notes.",
                }
            ],
        )
        logger.info("Wrote release notes for %s from %d pull requests", version, len(prs))
        return reply.content[0].text
'''


def test_anthropic_client_call() -> None:
    sink = "self.client.messages.create"
    assert scan(PATH, NOTES.encode()) == [
        py(
            "app.notes.SUMMARY_SYSTEM",
            (5, 8),
            "You are a release-notes writer.\nUse short bullet points and never invent changes.\n",
            name="SUMMARY_SYSTEM",
        ),
        # the class docstring (line 12) is not a candidate
        py(
            "app.notes.ReleaseNotes.STYLE_GUIDE",
            (14, 17),
            "Write in the imperative mood. "
            "Group entries by component and keep each under 80 characters.",
            assembled=True,
            name="STYLE_GUIDE",
        ),
        py(
            "app.notes.ReleaseNotes.write.system",
            27,
            "{SUMMARY_SYSTEM}\nAlways end with a one-line summary.\n{self.STYLE_GUIDE}",
            assembled=True,
            sink=sink,
            keyword="system",
        ),
        py(
            "app.notes.ReleaseNotes.write.content",
            31,
            "Version {version} merged these PRs:\n{listing}\nWrite notes.",
            assembled=True,
            sink=sink,
            keyword="content",
        ),
        py(
            "app.notes.ReleaseNotes.write.info",
            35,
            "Wrote release notes for %s from %d pull requests",
            sink="logger.info",
        ),
    ]


CASES = [
    pytest.param(
        "GREETING = 'It\\'s a tab:\\there, a newline\\nand \\u00e9 and \\x41 and \\N{BULLET}.'",
        py(
            "app.prompts.GREETING",
            1,
            "It's a tab:\there, a newline\nand é and A and •.",
            name="GREETING",
        ),
        id="escapes",
    ),
    pytest.param(
        r'PATTERN = r"^\d{3}-\d{4}$ is the phone number pattern we accept"',
        py(
            "app.prompts.PATTERN",
            1,
            r"^\d{3}-\d{4}$ is the phone number pattern we accept",
            name="PATTERN",
        ),
        id="raw",
    ),
    pytest.param(
        'SYSTEM = """You are a helpful assistant.\nAnswer briefly and cite sources."""',
        py(
            "app.prompts.SYSTEM",
            (1, 2),
            "You are a helpful assistant.\nAnswer briefly and cite sources.",
            name="SYSTEM",
        ),
        id="triple-quoted",
    ),
    pytest.param(
        "SYSTEM = '''Single-quoted triple string\nthat spans two lines.'''",
        py(
            "app.prompts.SYSTEM",
            (1, 2),
            "Single-quoted triple string\nthat spans two lines.",
            name="SYSTEM",
        ),
        id="triple-single-quoted",
    ),
    pytest.param(
        'def ask(q, n):\n    return f"Answer {q!r} in {n:>3} words, {{literally}} in braces."',
        py(
            "app.prompts.ask",
            2,
            "Answer {q} in {n} words, {literally} in braces.",
            assembled=True,
        ),
        id="f-string",
    ),
    pytest.param(
        'P = rf"Raw f-string keeps \\d and fills {value} for the reader."',
        py(
            "app.prompts.P",
            1,
            "Raw f-string keeps \\d and fills {value} for the reader.",
            assembled=True,
            name="P",
        ),
        id="raw-f-string",
    ),
    pytest.param(
        'INTRO = ("You are a support bot. "\n         "Be polite and answer briefly.")',
        py(
            "app.prompts.INTRO",
            (1, 2),
            "You are a support bot. Be polite and answer briefly.",
            assembled=True,
            name="INTRO",
        ),
        id="implicit-concatenation",
    ),
    pytest.param(
        'PROMPT = "Summarize this for " + audience + " in plain words please."',
        py(
            "app.prompts.PROMPT",
            1,
            "Summarize this for {audience} in plain words please.",
            assembled=True,
            name="PROMPT",
        ),
        id="plus-concatenation",
    ),
    pytest.param(
        'RULES = "\\n".join(["Never guess.", "Cite the source document by its title."])',
        py(
            "app.prompts.RULES",
            1,
            "Never guess.\nCite the source document by its title.",
            assembled=True,
            name="RULES",
        ),
        id="join",
    ),
    pytest.param(
        'TEXT = """\n   Some text that is long enough for a candidate.\n""".strip()',
        py(
            "app.prompts.TEXT",
            (1, 3),
            "Some text that is long enough for a candidate.",
            name="TEXT",
        ),
        id="strip",
    ),
    pytest.param(
        'MSG = "Dear {name}, your order {order} has shipped today.".format(name=n, order=o)',
        py(
            "app.prompts.MSG",
            1,
            "Dear {name}, your order {order} has shipped today.",
            name="MSG",
        ),
        id="format-call",
    ),
    pytest.param(
        'T = "Plain strings keep {{double braces}} as written, for str.format."',
        py(
            "app.prompts.T",
            1,
            "Plain strings keep {{double braces}} as written, for str.format.",
            name="T",
        ),
        id="plain-double-braces",
    ),
    pytest.param(
        'MSG = "Dear %s, your order %s has shipped today, thank you." % (n, o)',
        py(
            "app.prompts.MSG",
            1,
            "Dear %s, your order %s has shipped today, thank you.",
            name="MSG",
        ),
        id="percent-format",
    ),
    pytest.param(
        'class Bot:\n    TEMPLATE = "Hello {name}, here is your weekly digest of news."\n',
        py(
            "app.prompts.Bot.TEMPLATE",
            2,
            "Hello {name}, here is your weekly digest of news.",
            name="TEMPLATE",
        ),
        id="class-attribute",
    ),
    pytest.param(
        "class Bot:\n"
        "    def run(self):\n"
        '        local_prompt = "Translate the following text into French please."\n',
        py(
            "app.prompts.Bot.run.local_prompt",
            3,
            "Translate the following text into French please.",
            name="local_prompt",
        ),
        id="method-local",
    ),
    pytest.param(
        "class Bot:\n"
        "    def __init__(self):\n"
        '        self.instructions = "Answer only from the provided context, nothing else."\n',
        py(
            "app.prompts.Bot.__init__.instructions",
            3,
            "Answer only from the provided context, nothing else.",
            name="instructions",
        ),
        id="self-attribute",
    ),
    pytest.param(
        'def go():\n    llm.generate(prompt="Write a haiku about the sea and the moon.")',
        py(
            "app.prompts.go.prompt",
            2,
            "Write a haiku about the sea and the moon.",
            sink="llm.generate",
            keyword="prompt",
        ),
        id="keyword-argument",
    ),
    pytest.param(
        'def go():\n    llm.generate("Write a limerick about a cat and a tall hat.")',
        py(
            "app.prompts.go.generate",
            2,
            "Write a limerick about a cat and a tall hat.",
            sink="llm.generate",
        ),
        id="positional-argument",
    ),
    pytest.param(
        'MESSAGES = [{"role": "system",\n'
        '             "content": "You are a strict JSON generator, nothing else."}]',
        py(
            "app.prompts.MESSAGES.content",
            2,
            "You are a strict JSON generator, nothing else.",
            name="MESSAGES",
            keyword="content",
        ),
        id="dict-in-list",
    ),
    pytest.param(
        'def ask(q: str = "What is the capital of the country you live in?"):\n    pass',
        py(
            "app.prompts.ask.q",
            1,
            "What is the capital of the country you live in?",
            name="q",
        ),
        id="default-parameter",
    ),
    pytest.param(
        'def f():\n    """A docstring that is long enough to be a candidate otherwise."""',
        None,
        id="docstring-ignored",
    ),
    pytest.param(
        '"""A module docstring that is long enough to be a candidate otherwise."""',
        None,
        id="module-docstring-ignored",
    ),
    pytest.param(
        'DATA = b"Bytes are not text, even when they are long enough to count."',
        None,
        id="bytes-ignored",
    ),
    pytest.param(
        'KEYS = {"a key that is long enough to be a candidate on its own": 1}',
        None,
        id="dict-key-ignored",
    ),
]


@pytest.mark.parametrize(("source", "expected"), CASES)
def test_shapes(source: str, expected: Candidate | None) -> None:
    found = scan("app/prompts.py", source.encode())
    assert found == ([] if expected is None else [replace(expected, path="app/prompts.py")])


def test_sql_html_regex_log_are_still_returned() -> None:
    src = (
        'QUERY = "SELECT id, name FROM users WHERE active = 1 ORDER BY name"\n'
        'PAGE = "<html><body><h1>Welcome to the dashboard</h1></body></html>"\n'
        'EMAIL = re.compile(r"^[\\w.+-]+@[\\w-]+\\.[\\w.]+$ with some padding text")\n'
        'log.warning("Retrying the upstream request after a timeout of %s", t)\n'
    )
    assert [(c.symbol, c.text) for c in scan("app/db.py", src.encode())] == [
        ("app.db.QUERY", "SELECT id, name FROM users WHERE active = 1 ORDER BY name"),
        ("app.db.PAGE", "<html><body><h1>Welcome to the dashboard</h1></body></html>"),
        ("app.db.compile", "^[\\w.+-]+@[\\w-]+\\.[\\w.]+$ with some padding text"),
        ("app.db.warning", "Retrying the upstream request after a timeout of %s"),
    ]


def test_nested_functions_and_decorators() -> None:
    src = (
        "@router.post('/ask')\n"
        "async def ask(body):\n"
        "    def inner():\n"
        '        return "Inner function prompt that is long enough to count."\n'
        "    return inner()\n"
    )
    assert [(c.symbol, c.line_start) for c in scan("api/routes.py", src.encode())] == [
        ("api.routes.ask.inner", 4)
    ]


def test_a_join_that_would_amplify_the_source_is_not_built() -> None:
    """Security review P7a: a large separator joined between many elements would build text
    many times the file's size. A join whose result passes the source size cap yields no
    candidate (and is never built)."""
    import time

    from lite_prompt.code.scanner import MAX_SOURCE_BYTES, scan

    sep = "s" * 300_000
    source = f'BIG = "{sep}".join([{", ".join(chr(34) + "a" + chr(34) for _ in range(2_000))}])\n'
    started = time.monotonic()
    found = scan("app/big.py", source.encode())
    assert time.monotonic() - started < 2.0
    assert all(len(c.text) <= MAX_SOURCE_BYTES for c in found)
