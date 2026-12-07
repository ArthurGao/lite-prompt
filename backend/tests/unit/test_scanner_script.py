"""TypeScript / JavaScript shapes for the code scanner (design §18.1, §18.6 P7a)."""

from dataclasses import replace

import pytest

from lite_prompt.code import Candidate, Language
from lite_prompt.code.scanner import scan

PATH = "src/support/summarizer.ts"


def ts(
    symbol: str,
    line: int | tuple[int, int],
    text: str,
    *,
    assembled: bool = False,
    name: str | None = None,
    sink: str | None = None,
    keyword: str | None = None,
    path: str = PATH,
    language: Language = "typescript",
) -> Candidate:
    start, end = (line, line) if isinstance(line, int) else line
    return Candidate(path, language, symbol, start, end, text, assembled, name, sink, keyword)


SUMMARIZER = r"""import OpenAI from "openai";

const openai = new OpenAI();

export const SUPPORT_SYSTEM_PROMPT =
  "You are a support agent for Fabrikam. Answer in the customer's language.";

export class TicketSummarizer {
  private readonly rules = [
    "Never promise refunds or credits.",
    "Escalate legal threats to a human.",
  ].join("\n");

  async summarize(ticket: Ticket): Promise<string> {
    const completion = await openai.chat.completions.create({
      model: "gpt-4o-mini",
      messages: [
        { role: "system", content: SUPPORT_SYSTEM_PROMPT + "\n" + this.rules },
        {
          role: "user",
          content: `Summarize ticket ${ticket.id} from ${ticket.customer.name}:\n${ticket.body}`,
        },
      ],
    });
    console.warn(`Summary for ${ticket.id} took longer than the configured budget`);
    return completion.choices[0].message.content ?? "";
  }
}
"""


def test_openai_call_with_template_literal() -> None:
    owner = "src.support.summarizer.TicketSummarizer"
    assert scan(PATH, SUMMARIZER.encode()) == [
        ts(
            "src.support.summarizer.SUPPORT_SYSTEM_PROMPT",
            6,
            "You are a support agent for Fabrikam. Answer in the customer's language.",
            name="SUPPORT_SYSTEM_PROMPT",
        ),
        ts(
            f"{owner}.rules",
            (9, 12),
            "Never promise refunds or credits.\nEscalate legal threats to a human.",
            assembled=True,
            name="rules",
        ),
        # line 18's system content is "{SUPPORT_SYSTEM_PROMPT}\n{this.rules}": 36 characters
        ts(
            f"{owner}.summarize.content",
            21,
            "Summarize ticket {ticket.id} from {ticket.customer.name}:\n{ticket.body}",
            assembled=True,
            sink="openai.chat.completions.create",
            keyword="content",
        ),
        ts(
            f"{owner}.summarize.warn",
            25,
            "Summary for {ticket.id} took longer than the configured budget",
            assembled=True,
            sink="console.warn",
        ),
    ]


CASES = [
    pytest.param(
        "const A = 'It\\'s \\u{1F600}, \\x41, \\u00e9 and a tab\\there, long enough';",
        ts("src.llm.A", 1, "It's \U0001f600, A, é and a tab\there, long enough", name="A"),
        id="escapes",
    ),
    pytest.param(
        'const B = "Surrogate pair \\ud83d\\ude00 joins into one character here";',
        ts("src.llm.B", 1, "Surrogate pair \U0001f600 joins into one character here", name="B"),
        id="surrogate-pair",
    ),
    pytest.param(
        "let T = `Hello ${user.name}, \\`quoted\\` ${a + b} and more text`;",
        ts(
            "src.llm.T",
            1,
            "Hello {user.name}, `quoted` {a + b} and more text",
            assembled=True,
            name="T",
        ),
        id="template-literal",
    ),
    pytest.param(
        "const M = `Line one of a multi-line template\n  line two keeps its indent`;",
        ts(
            "src.llm.M",
            (1, 2),
            "Line one of a multi-line template\n  line two keeps its indent",
            name="M",
        ),
        id="template-multiline",
    ),
    pytest.param(
        "var C = 'Summarize this for ' + audience + \" in plain words please.\";",
        ts(
            "src.llm.C",
            1,
            "Summarize this for {audience} in plain words please.",
            assembled=True,
            name="C",
        ),
        id="concatenation",
    ),
    pytest.param(
        'const D = ["You are terse.", "Answer with one sentence only."].join(" ");',
        ts(
            "src.llm.D",
            1,
            "You are terse. Answer with one sentence only.",
            assembled=True,
            name="D",
        ),
        id="join",
    ),
    pytest.param(
        'const D = ["You are terse.", "Answer with one sentence only.", tail].join();',
        ts(
            "src.llm.D",
            1,
            "You are terse.,Answer with one sentence only.,{tail}",
            assembled=True,
            name="D",
        ),
        id="join-default-separator",
    ),
    pytest.param(
        "const S = `\n    Indented text that is trimmed on both ends.\n`.trim();",
        ts("src.llm.S", (1, 3), "Indented text that is trimmed on both ends.", name="S"),
        id="trim",
    ),
    pytest.param(
        'class Agent {\n  static system = "You are an agent that plans before acting.";\n}',
        ts(
            "src.llm.Agent.system",
            2,
            "You are an agent that plans before acting.",
            name="system",
        ),
        id="class-field",
    ),
    pytest.param(
        "class Agent {\n"
        "  run() {\n"
        '    this.instructions = "Answer only from the provided context, nothing else.";\n'
        "  }\n"
        "}",
        ts(
            "src.llm.Agent.run.instructions",
            3,
            "Answer only from the provided context, nothing else.",
            name="instructions",
        ),
        id="this-assignment",
    ),
    pytest.param(
        "function build() {\n  let prompt = 'Explain the stack trace to a beginner, kindly.';\n}",
        ts(
            "src.llm.build.prompt",
            2,
            "Explain the stack trace to a beginner, kindly.",
            name="prompt",
        ),
        id="function-local",
    ),
    pytest.param(
        "export const ask = async (q: string) => {\n"
        '  return await anthropic.messages.create({ system: "Be brief, be kind, be right." });\n'
        "};",
        None,
        id="short-object-property",
    ),
    pytest.param(
        "export const ask = async (q: string) => {\n"
        "  return await anthropic.messages.create({\n"
        '    system: "You are a careful assistant that answers in English.",\n'
        "  });\n"
        "};",
        ts(
            "src.llm.ask.system",
            3,
            "You are a careful assistant that answers in English.",
            sink="anthropic.messages.create",
            keyword="system",
        ),
        id="arrow-function-object-property",
    ),
    pytest.param(
        'const cfg = { "system prompt": "Quoted keys are read without their quotes, too." };',
        ts(
            "src.llm.cfg.system prompt",
            1,
            "Quoted keys are read without their quotes, too.",
            name="cfg",
            keyword="system prompt",
        ),
        id="quoted-object-key",
    ),
    pytest.param(
        'llm.complete("Write a short poem about autumn leaves falling.");',
        ts(
            "src.llm.complete",
            1,
            "Write a short poem about autumn leaves falling.",
            sink="llm.complete",
        ),
        id="call-argument",
    ),
    pytest.param(
        'const r = new Request("A constructor argument that is long enough to count.");',
        ts(
            "src.llm.Request",
            1,
            "A constructor argument that is long enough to count.",
            sink="Request",
        ),
        id="new-argument",
    ),
    pytest.param(
        'import { long } from "./a/module/path/that/is/long/enough/to/count/here";',
        None,
        id="import-ignored",
    ),
    pytest.param(
        'type Mode = "a literal type that is long enough to be a candidate";',
        None,
        id="literal-type-ignored",
    ),
]


@pytest.mark.parametrize(("source", "expected"), CASES)
def test_shapes(source: str, expected: Candidate | None) -> None:
    found = scan("src/llm.ts", source.encode())
    assert found == ([] if expected is None else [replace(expected, path="src/llm.ts")])


def test_jsx_text_and_attributes_are_ignored() -> None:
    src = (
        "export function Banner() {\n"
        '  const label = "A label in a variable is a candidate like any other.";\n'
        "  return (\n"
        '    <div title="An attribute string that is long enough to count here">\n'
        "      Plain JSX text that is long enough to be a candidate otherwise.\n"
        "      {label}\n"
        "    </div>\n"
        "  );\n"
        "}\n"
    )
    expected = [
        ("src.Banner.Banner.label", 2, "A label in a variable is a candidate like any other.")
    ]
    for path, language in (("src/Banner.tsx", "typescript"), ("src/Banner.jsx", "javascript")):
        found = scan(path, src.encode())
        assert [(c.symbol, c.line_start, c.text) for c in found] == expected
        assert [c.language for c in found] == [language]


def test_javascript_module() -> None:
    src = (
        "const OpenAI = require('openai');\n"
        "module.exports.SYSTEM = 'You are a commit message writer, imperative mood.';\n"
        "exports.make = function () {\n"
        "  return `Write a commit message for:\\n${diff}`;\n"
        "};\n"
    )
    assert scan("lib/commit.mjs", src.encode()) == [
        ts(
            "lib.commit.SYSTEM",
            2,
            "You are a commit message writer, imperative mood.",
            name="SYSTEM",
            path="lib/commit.mjs",
            language="javascript",
        ),
    ]


def test_sql_html_regex_log_are_still_returned() -> None:
    src = (
        'const sql = "SELECT id, name FROM users WHERE active = true ORDER BY name";\n'
        'const html = "<section><h2>Your weekly summary is ready</h2></section>";\n'
        'const re = new RegExp("^[a-z0-9._%+-]+@[a-z0-9.-]+\\\\.[a-z]{2,}$ padding");\n'
        'logger.info("Fetched the upstream records in the expected time window");\n'
    )
    assert [(c.symbol, c.text) for c in scan("src/db.js", src.encode())] == [
        ("src.db.sql", "SELECT id, name FROM users WHERE active = true ORDER BY name"),
        ("src.db.html", "<section><h2>Your weekly summary is ready</h2></section>"),
        ("src.db.RegExp", "^[a-z0-9._%+-]+@[a-z0-9.-]+\\.[a-z]{2,}$ padding"),
        ("src.db.info", "Fetched the upstream records in the expected time window"),
    ]
