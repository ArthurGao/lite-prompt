"""The static score (design §18.2): realistic prompts and realistic non-prompts, each with the band
it must land in and the reasons it must give."""

from dataclasses import replace

import pytest

from lite_prompt.code import DROP_BELOW, PROMPT_AT, Candidate, Scored
from lite_prompt.code.score import score

BASE = Candidate(
    path="src/Service.cs",
    language="csharp",
    symbol="Acme.Service.Run.text",
    line_start=10,
    line_end=12,
    text="",
    assembled=False,
    name=None,
    sink=None,
    keyword=None,
)


def cand(
    text: str,
    *,
    name: str | None = None,
    sink: str | None = None,
    keyword: str | None = None,
    symbol: str | None = None,
    language: str = "csharp",
) -> Candidate:
    return replace(
        BASE,
        text=text,
        name=name,
        sink=sink,
        keyword=keyword,
        symbol=symbol or f"Acme.Service.Run.{name or 'value'}",
        language=language,  # type: ignore[arg-type]
    )


def band(scored: Scored) -> str:
    if scored.value >= PROMPT_AT:
        return "prompt"
    if scored.value >= DROP_BELOW:
        return "uncertain"
    return "dropped"


SYSTEM = (
    "You are a drafting assistant for project managers.\n"
    "Use only the facts in the source document.\n"
    "Do not invent dates or names.\n"
    "Return JSON with the keys summary and risks.\n"
)

CASES: list[tuple[str, Candidate, str, list[str]]] = [
    (
        "C# const system prompt passed nowhere yet",
        cand(SYSTEM, name="SystemPrompt"),
        "prompt",
        ["name: SystemPrompt", "shape: instructions ('You are', 'Use only', 'Do not')"],
    ),
    (
        "system= argument of the Anthropic SDK, one line",
        cand(
            "You are a helpful assistant that answers questions about invoices.",
            sink="client.messages.create",
            keyword="system",
            language="python",
        ),
        "prompt",
        ["sink: client.messages.create (system)", "shape: instructions ('You are')"],
    ),
    (
        "Semantic Kernel system message with an interpolated source",
        cand(
            "You are reviewing a tender.\nSummarise the requirements in <document>{sourceDocument}"
            "</document> as numbered rules.\nNever add requirements that are not in the text.",
            name="systemPrompt",
            sink="chatHistory.AddSystemMessage",
        ),
        "prompt",
        [
            "name: systemPrompt",
            "sink: chatHistory.AddSystemMessage",
            "shape: instructions ('You are', '<tags>', 'Never')",
            "template: {sourceDocument}",
        ],
    ),
    (
        "Python f-string user prompt with labelled sections",
        cand(
            "Question: {question}\n\nContext:\n{context}\n\nAnswer in two sentences.",
            name="user_prompt",
            symbol="app.rag.build.user_prompt",
            language="python",
        ),
        "prompt",  # was "uncertain" before the 2026-12-07 calibration: a user prompt template
        [
            "name: user_prompt",
            "shape: instructions ('sections', 'Answer in')",
            "template: {question}, {context}",
        ],
    ),
    (
        "TS template literal passed to generateText",
        cand(
            "Translate the following text into French. Respond with the translation only.\n"
            "Text: {input}",
            sink="generateText",
            keyword="prompt",
            language="typescript",
        ),
        "prompt",
        [
            "sink: generateText (prompt)",
            "shape: instructions ('Respond with', 'sections')",
            "template: {input}",
        ],
    ),
    (
        "a Jinja template constant",
        cand(
            "You are grading an answer.\nQuestion: {{ question }}\nAnswer: {{ answer }}\n"
            "Reply with PASS or FAIL.",
            name="GRADER_TEMPLATE",
            symbol="evals.grader.GRADER_TEMPLATE",
            language="python",
        ),
        "prompt",
        [
            "name: GRADER_TEMPLATE",
            "shape: instructions ('You are', 'sections', 'Reply with')",
            "template: {{ question }}, {{ answer }}",
        ],
    ),
    (
        "instruction-shaped text with no name or sink: for the model review",
        cand(
            "You are a classifier.\n1. Read the ticket.\n2. Pick one label.\n"
            "Do not explain your choice.",
            name="text",
        ),
        "uncertain",
        ["shape: instructions ('You are', 'numbered rules', 'Do not')"],
    ),
    (
        "text-to-SQL prompt mentioning SELECT is still a prompt",
        cand(
            "You are a SQL expert. Given the schema below, write one SELECT statement that "
            "answers the question. Do not use DELETE or UPDATE.\nSchema: {schema}",
            name="sqlPrompt",
            sink="client.chat.completions.create",
            keyword="content",
        ),
        "prompt",
        [
            "name: sqlPrompt",
            "sink: client.chat.completions.create (content)",
            "shape: instructions ('You are', 'Given the', 'Do not')",
            "template: {schema}",
        ],
    ),
    (
        "a long string named like a prompt, nothing else: uncertain",
        cand("Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do", name="promptText"),
        "uncertain",
        ["name: promptText"],
    ),
    # non-prompts
    (
        "SQL query",
        cand(
            "SELECT p.Id, p.Name FROM Projects p WHERE p.TenantId = @tenantId ORDER BY p.Name",
            name="query",
            sink="connection.QueryAsync",
        ),
        "dropped",
        ["negative: SQL"],
    ),
    (
        "SQL in a variable named like a template",
        cand(
            "INSERT INTO audit_log (user_id, action, created_at) VALUES ($1, $2, now())",
            name="insertTemplate",
            language="typescript",
        ),
        "dropped",
        ["name: insertTemplate", "negative: SQL"],
    ),
    (
        "HTML email template",
        cand(
            '<div class="card"><h1>{title}</h1><p>Hello {name}, your report is ready.</p></div>',
            name="emailTemplate",
        ),
        "dropped",
        ["name: emailTemplate", "template: {title}, {name}", "negative: HTML / XML markup"],
    ),
    (
        "regex",
        cand(
            r"^(?<user>[a-z0-9._%+-]+)@(?<domain>[a-z0-9.-]+\.[a-z]{2,})$",
            name="EmailPattern",
        ),
        "dropped",
        ["negative: regex"],
    ),
    (
        "URL",
        cand(
            "https://api.example.com/v1/projects/{projectId}/documents?include=metadata",
            name="documentsUrl",
        ),
        "dropped",
        ["negative: URL"],
    ),
    (
        "file path",
        cand("/var/lib/acme/exports/{tenant}/reports/monthly-summary.csv", name="exportPath"),
        "dropped",
        ["negative: file path"],
    ),
    (
        "log message",
        cand(
            "Failed to process document {documentId} for tenant {tenantId}; retrying",
            sink="_logger.LogError",
        ),
        "dropped",
        ["negative: log message"],
    ),
    (
        "exception message",
        cand(
            "The document must not be locked by another user when it is published",
            sink="new InvalidOperationException",
        ),
        "dropped",
        ["shape: instructions ('must')", "negative: exception message"],
    ),
    (
        "user-facing UI copy",
        cand(
            "Your session has expired. Please sign in again to continue working.",
            name="SessionExpiredMessage",
        ),
        "dropped",
        ["negative: UI copy"],
    ),
    (
        "JSON sample",
        cand(
            '{"name": "Example project", "items": [1, 2, 3], "active": true, "owner": null}',
            name="sampleJson",
            language="typescript",
        ),
        "dropped",
        ["negative: JSON"],
    ),
    (
        "plain long string",
        cand("The quick brown fox jumps over the lazy dog near the river bank", name="motto"),
        "dropped",
        [],
    ),
]


@pytest.mark.parametrize(
    ("candidate", "expected_band", "reasons"),
    [pytest.param(c, b, r, id=label) for label, c, b, r in CASES],
)
def test_score_bands_and_reasons(
    candidate: Candidate, expected_band: str, reasons: list[str]
) -> None:
    scored = score(candidate)
    assert (band(scored), list(scored.reasons)) == (expected_band, reasons), scored.value
    assert 0.0 <= scored.value <= 1.0


def test_score_is_deterministic() -> None:
    c = cand(SYSTEM, name="SystemPrompt", sink="client.messages.create", keyword="system")
    assert score(c) == score(c)
    assert score(c).value == 1.0  # every positive signal: clamped at 1


def test_thresholds_are_inclusive_at_the_bands_lower_edge() -> None:
    """0.35 exactly is uncertain, not dropped; integer points, so no float drift."""
    # a 35-point name (since 2026-12-07 a name saying "prompt" is worth 50)
    scored = score(cand("Lorem ipsum dolor sit amet, consectetur adipiscing", name="instructions"))
    assert scored.value == DROP_BELOW


def test_name_falls_back_to_the_symbols_last_part() -> None:
    scored = score(cand(SYSTEM, symbol="Acme.Prompts.BuildSystemPrompt"))
    assert scored.reasons[0] == "name: BuildSystemPrompt"


@pytest.mark.parametrize(
    "sink",
    [
        "ChatMessage.CreateSystemMessage",
        "new SystemChatMessage",
        "openai.chat.completions.create",
        "model.generate_content",
        "llm.invoke",
        "chat.CompleteChatAsync",
        "ChatPromptTemplate.from_messages",
        "streamText",
        "kernel.InvokePromptAsync",
    ],
)
def test_llm_sinks_are_recognised(sink: str) -> None:
    assert score(cand("Summarise the meeting notes for the weekly report", sink=sink)).reasons == (
        f"sink: {sink}",
    )


@pytest.mark.parametrize(
    "sink", ["builder.Create", "Console.WriteLine", "http.post", "StringBuilder.Append"]
)
def test_other_calls_are_not_sinks(sink: str) -> None:
    reasons = score(cand("Summarise the meeting notes for the weekly report", sink=sink)).reasons
    assert not any(r.startswith("sink:") for r in reasons)


# Calibration from the first real run (2026-12-07): three plain prompts in the demo repo landed in
# the uncertain band. Two clear signals together must make a prompt; one alone stays uncertain.

RAW_FALLBACK = (
    "You are PPMai, the assistant inside PPM Visual Documents.\n"
    "Turn the customer's procedure into a Process Picture Map draft: short numbered steps, "
    "one action each.\n"
    "Work only from the source. Never invent a step, a value, a part number or a warning.\n"
)


def test_a_prompt_named_prompt_with_instructions_is_a_prompt() -> None:
    got = score(cand(RAW_FALLBACK, name="FallbackSystemPrompt"))
    assert got.value >= PROMPT_AT, got


def test_a_literal_given_to_a_system_message_constructor_is_a_prompt() -> None:
    text = (
        "List every warning, caution and item of personal protective equipment\n"
        "in the source. For each one return the step it belongs to, the level\n"
        "and the exact wording. Do not soften a safety statement."
    )
    got = score(cand(text, sink="ChatMessage.CreateSystemMessage"))
    assert got.value >= PROMPT_AT, got
    assert got.reasons[0] == "sink: ChatMessage.CreateSystemMessage"


def test_a_template_named_prompt_with_an_instruction_is_a_prompt() -> None:
    text = (
        "Rewrite this Process Picture Map step so it is one short action that starts with a verb.\n"
        "Keep every value exactly as written. Do not add a warning that is not in the step.\n"
        "House style: {style}.\nStep: {step}"
    )
    got = score(cand(text, name="prompt", language="typescript"))
    assert got.value >= PROMPT_AT, got


def test_a_name_alone_stays_uncertain() -> None:
    got = score(
        cand("Please sign in to continue to your account settings page now.", name="loginPrompt")
    )
    assert DROP_BELOW <= got.value < PROMPT_AT, got


def test_the_template_reason_names_what_the_variables_panel_names() -> None:
    """One placeholder grammar (template.placeholders) for the score's reason and the variables
    panel: `{0}` and `{name,10}` are placeholders; `${a + b}` is an expression, not one."""
    text = "Summarise ticket {0} for {name,10} in two lines. Do not add totals like ${a + b}."
    got = score(cand(text, name="userPrompt"))
    assert [r for r in got.reasons if r.startswith("template:")] == ["template: {0}, {name}"]


@pytest.mark.timing
def test_hostile_text_is_scored_in_linear_time() -> None:
    """Security review P7a: `<a>` repeated with no closing tag made the tag-pair regex scan the
    rest of the text from every opening (quadratic). A 600 KB candidate scores in well under a
    second."""
    import time

    text = "You are a helpful assistant. " + "<a>" * 200_000
    started = time.monotonic()
    score(cand(text, name="systemPrompt"))
    assert time.monotonic() - started < 1.0


def test_a_tag_pair_is_still_found_after_unclosed_tags() -> None:
    text = "<x> <y> You are a reviewer. <source>{doc}</source> Answer in one line."
    got = score(cand(text, name="systemPrompt"))
    assert any(r.startswith("shape: ") and "'<tags>'" in r for r in got.reasons), got.reasons


def test_an_exit_message_is_not_a_prompt() -> None:
    """Found on anthropic-quickstarts (2026-12-07): `raise SystemExit("... must ... Never ...")`
    scored 0.75 — "system" in the exception's name counted as a system-message sink."""
    text = "Set ANTHROPIC_API_KEY first. Never commit it; you must create a key in the console."
    got = score(cand(text, sink="SystemExit", symbol="app.cli.cmd_environment.SystemExit"))
    assert got.value < DROP_BELOW, got
    assert "negative: exception message" in got.reasons
    assert not any(r.startswith("sink:") for r in got.reasons)


@pytest.mark.parametrize(
    "sink", ["new SystemChatMessage", "ChatMessage.CreateSystemMessage", "history.AddSystemMessage"]
)
def test_system_message_constructors_still_count_as_a_system_sink(sink: str) -> None:
    got = score(cand(SYSTEM, sink=sink))
    assert any(r.startswith("sink:") for r in got.reasons), got.reasons
