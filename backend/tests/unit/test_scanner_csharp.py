"""C# shapes for the code scanner (design §18.1, §18.6 P7a)."""

from dataclasses import replace

import pytest

from lite_prompt.code import Candidate
from lite_prompt.code.scanner import scan

PATH = "src/Claims/ClaimTriageService.cs"


def cs(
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
    return Candidate(path, "csharp", symbol, start, end, text, assembled, name, sink, keyword)


SERVICE = r"""using System.Text;
using Azure.AI.OpenAI;
using Microsoft.SemanticKernel.ChatCompletion;

namespace Contoso.Claims.Services;

public sealed class ClaimTriageService
{
    private const string SystemPersona = "You are a claims triage assistant for Contoso.";
    private static readonly string Refusal =
        @"If the claim is outside policy scope, reply ""OUT_OF_SCOPE"" and stop.";

    [Description("Triage one claim and return the category as JSON for the UI")]
    public async Task<string> TriageAsync(Claim claim, CancellationToken ct)
    {
        var sb = new StringBuilder();
        sb.AppendLine(SystemPersona);
        sb.AppendLine("Classify the claim into exactly one category: auto, home, travel.")
          .AppendLine("Return JSON: {\"category\": string, \"confidence\": number}.");
        sb.Append($"Policy holder region: {claim.Region}");

        var history = new ChatHistory();
        history.AddSystemMessage(sb.ToString());
        var userPrompt = $"Claim {claim.Id} filed {claim.FiledOn:yyyy-MM-dd}:\n{claim.Description}";
        history.AddUserMessage(userPrompt);

        var options = new ChatCompletionsOptions
        {
            DeploymentName = "gpt-4o-claims-triage-deployment-eastus2",
            Messages =
            {
                new ChatRequestSystemMessage("Answer only with the JSON object described above."),
            },
        };
        var response = await _client.GetChatCompletionsAsync(options, ct);
        logger.LogInformation("Triage finished for claim {ClaimId} in {Elapsed} ms", claim.Id);
        return response.Value.Choices[0].Message.Content;
    }
}
"""

OWNER = "Contoso.Claims.Services.ClaimTriageService"


def test_semantic_kernel_service() -> None:
    assert scan(PATH, SERVICE.encode()) == [
        cs(
            f"{OWNER}.SystemPersona",
            9,
            "You are a claims triage assistant for Contoso.",
            name="SystemPersona",
        ),
        cs(
            f"{OWNER}.Refusal",
            11,
            'If the claim is outside policy scope, reply "OUT_OF_SCOPE" and stop.',
            name="Refusal",
        ),
        # the attribute on line 13 is ignored; the three Append calls are one candidate
        cs(
            f"{OWNER}.TriageAsync.sb",
            (17, 20),
            "{SystemPersona}\n"
            "Classify the claim into exactly one category: auto, home, travel.\n"
            'Return JSON: {"category": string, "confidence": number}.\n'
            "Policy holder region: {claim.Region}",
            assembled=True,
            name="sb",
        ),
        cs(
            f"{OWNER}.TriageAsync.userPrompt",
            24,
            "Claim {claim.Id} filed {claim.FiledOn}:\n{claim.Description}",
            assembled=True,
            name="userPrompt",
        ),
        # DeploymentName (line 29) is 39 characters: under MIN_LENGTH
        cs(
            f"{OWNER}.TriageAsync.ChatRequestSystemMessage",
            32,
            "Answer only with the JSON object described above.",
            sink="ChatRequestSystemMessage",
        ),
        cs(
            f"{OWNER}.TriageAsync.LogInformation",
            36,
            "Triage finished for claim {ClaimId} in {Elapsed} ms",
            sink="logger.LogInformation",
        ),
    ]


def test_min_length_boundary() -> None:
    src = f'class C {{ string A = "{"a" * 39}"; string B = "{"b" * 40}"; }}'
    assert [c.name for c in scan("C.cs", src.encode())] == ["B"]


def member(body: str) -> bytes:
    """`body` as members of class C in namespace N; the first body line is line 4."""
    return f"namespace N;\nclass C\n{{\n{body}\n}}\n".encode()


def method(body: str) -> bytes:
    """`body` as statements of method C.M; the first body line is line 6."""
    return member(f"    void M()\n    {{\n{body}\n    }}")


MEMBER_CASES = [
    pytest.param(
        r'    const string P = "Tab\there, quote \"q\", hex \x41 and a \\ backslash.";',
        cs("N.C.P", 4, 'Tab\there, quote "q", hex A and a \\ backslash.', name="P"),
        id="regular-escapes",
    ),
    pytest.param(
        '    const string U = "unicode \\u00e9 and \\U0001F600 decoded from their escapes here";',
        cs("N.C.U", 4, "unicode \u00e9 and \U0001f600 decoded from their escapes here", name="U"),
        id="unicode-escapes",
    ),
    pytest.param(
        r'    static readonly string V = @"C:\temp\new ""quoted"" path, long enough here";',
        cs("N.C.V", 4, 'C:\\temp\\new "quoted" path, long enough here', name="V"),
        id="verbatim",
    ),
    pytest.param(
        '    const string R = """\n'
        "        You are a helpful assistant.\n"
        '          - keep "quotes" as they are\n'
        "\n"
        "        Done.\n"
        '        """;',
        cs(
            "N.C.R",
            (4, 9),
            'You are a helpful assistant.\n  - keep "quotes" as they are\n\nDone.',
            name="R",
        ),
        id="raw-multiline-trimmed",
    ),
    pytest.param(
        '    const string S = """A single-line raw string with "quotes" inside""";',
        cs("N.C.S", 4, 'A single-line raw string with "quotes" inside', name="S"),
        id="raw-single-line",
    ),
    pytest.param(
        '    string I(int n) => $"Total {n,8:N2} items for {user.Name} in {{braces}} now";',
        cs("N.C.I", 4, "Total {n} items for {user.Name} in {braces} now", assembled=True),
        id="interpolated-format-alignment",
    ),
    pytest.param(
        '    string I2() => $"Line one\\nline two for {name} with a tab\\there";',
        cs("N.C.I2", 4, "Line one\nline two for {name} with a tab\there", assembled=True),
        id="interpolated-escapes",
    ),
    pytest.param(
        '    string J() => $"""\n'
        "        Hello {name},\n"
        "            your order {order.Id} shipped.\n"
        '        """;',
        cs("N.C.J", (4, 7), "Hello {name},\n    your order {order.Id} shipped.", assembled=True),
        id="raw-interpolated",
    ),
    pytest.param(
        '    string J2 => $$"""Literal {braces} stay, {{value}} is a hole here""";',
        cs("N.C.J2", 4, "Literal {braces} stay, {value} is a hole here", assembled=True, name="J2"),
        id="raw-interpolated-double-dollar",
    ),
    pytest.param(
        r'    string K => $@"Path {dir}\file ""x"" is long enough to count";',
        cs("N.C.K", 4, 'Path {dir}\\file "x" is long enough to count', assembled=True, name="K"),
        id="verbatim-interpolated",
    ),
    pytest.param(
        r'    string K2 => @$"Path {dir}\file ""y"" is long enough to count";',
        cs("N.C.K2", 4, 'Path {dir}\\file "y" is long enough to count', assembled=True, name="K2"),
        id="verbatim-interpolated-at-first",
    ),
    pytest.param(
        '    string L = "First part of the prompt, " + topic + " and the second part.";',
        cs(
            "N.C.L",
            4,
            "First part of the prompt, {topic} and the second part.",
            assembled=True,
            name="L",
        ),
        id="concatenation",
    ),
    pytest.param(
        '    string L2 = "Multi-line concatenation, "\n'
        '        + "second line of it "\n'
        "        + GetName(user.Id);",
        cs(
            "N.C.L2",
            (4, 6),
            "Multi-line concatenation, second line of it {GetName(user.Id)}",
            assembled=True,
            name="L2",
        ),
        id="concatenation-multiline",
    ),
    pytest.param(
        '    string M = string.Join("\\n",\n'
        '        new[] { "Rule one: be brief.", "Rule two: cite every source." });',
        cs(
            "N.C.M",
            (4, 5),
            "Rule one: be brief.\nRule two: cite every source.",
            assembled=True,
            name="M",
        ),
        id="string-join-array",
    ),
    pytest.param(
        '    string M2 = String.Join(", ", ["alpha beta gamma", "delta epsilon", extra]);',
        cs("N.C.M2", 4, "alpha beta gamma, delta epsilon, {extra}", assembled=True, name="M2"),
        id="string-join-collection",
    ),
    pytest.param(
        '    string O = string.Concat("Prefix that is fairly long ", suffix, " end.");',
        cs("N.C.O", 4, "Prefix that is fairly long {suffix} end.", assembled=True, name="O"),
        id="string-concat",
    ),
    pytest.param(
        "    public string Instructions { get; } =\n"
        '        "Answer in English and keep it under 100 words.";',
        cs(
            "N.C.Instructions",
            5,
            "Answer in English and keep it under 100 words.",
            name="Instructions",
        ),
        id="property-initializer",
    ),
    pytest.param(
        '    string T = "   Leading and trailing spaces are trimmed away here.   ".Trim();',
        cs("N.C.T", 4, "Leading and trailing spaces are trimmed away here.", name="T"),
        id="trim",
    ),
    pytest.param(
        '    [Description("This attribute text is long enough to be a candidate string")]\n'
        "    void A() { }",
        None,
        id="attribute-ignored",
    ),
]


@pytest.mark.parametrize(("source", "expected"), MEMBER_CASES)
def test_member_shapes(source: str, expected: Candidate | None) -> None:
    found = scan("Svc.cs", member(source))
    assert found == ([] if expected is None else [replace(expected, path="Svc.cs")])


METHOD_CASES = [
    pytest.param(
        '        var prompt = "Explain the error message to a junior developer.";',
        cs("N.C.M.prompt", 6, "Explain the error message to a junior developer.", name="prompt"),
        id="local",
    ),
    pytest.param(
        '        ChatMessage.CreateSystemMessage("You are a careful reviewer of pull requests.");',
        cs(
            "N.C.M.CreateSystemMessage",
            6,
            "You are a careful reviewer of pull requests.",
            sink="ChatMessage.CreateSystemMessage",
        ),
        id="argument",
    ),
    pytest.param(
        "        await client.CompleteAsync(\n"
        '            prompt: "Summarize the document in three short lines.", ct);',
        cs(
            "N.C.M.prompt",
            7,
            "Summarize the document in three short lines.",
            sink="client.CompleteAsync",
            keyword="prompt",
        ),
        id="named-argument",
    ),
    pytest.param(
        '        var msg = new ChatMessage { Role = "system", Content = "Only answer invoices." };',
        None,
        id="object-initializer-short",
    ),
    pytest.param(
        "        var msg = new ChatMessage\n"
        "        {\n"
        '            Role = "system",\n'
        '            Content = "You only answer questions about invoices.",\n'
        "        };",
        cs(
            "N.C.M.Content",
            9,
            "You only answer questions about invoices.",
            sink="ChatMessage",
            keyword="Content",
        ),
        id="object-initializer",
    ),
    pytest.param(
        '        var body = new { role = "system", content = "You answer shipping questions." };',
        None,
        id="anonymous-object-short",
    ),
    pytest.param(
        "        var body = new\n"
        "        {\n"
        '            role = "system",\n'
        '            content = "You only answer questions about shipping.",\n'
        "        };",
        cs(
            "N.C.M.body.content",
            9,
            "You only answer questions about shipping.",
            name="body",
            keyword="content",
        ),
        id="anonymous-object",
    ),
    pytest.param(
        '        prompt = $"Rewrite {text} for a ten year old reader, simply.";',
        cs(
            "N.C.M.prompt",
            6,
            "Rewrite {text} for a ten year old reader, simply.",
            assembled=True,
            name="prompt",
        ),
        id="assignment",
    ),
    pytest.param(
        '        return "This is returned from the method directly, no name.";',
        cs("N.C.M", 6, "This is returned from the method directly, no name."),
        id="return",
    ),
]


@pytest.mark.parametrize(("source", "expected"), METHOD_CASES)
def test_method_shapes(source: str, expected: Candidate | None) -> None:
    found = scan("Svc.cs", method(source))
    assert found == ([] if expected is None else [replace(expected, path="Svc.cs")])


def test_string_builder_chain_in_one_method() -> None:
    src = method(
        "        var sb = new StringBuilder();\n"
        '        sb.Append("You are a translator. ").AppendLine("Keep the tone.");\n'
        "        sb.AppendLine();\n"
        '        sb.AppendFormat("Translate into {0}.", language);\n'
        "        sb.Append(text);\n"
        "        var other = new StringBuilder();\n"
        '        other.Append("A second builder is a second candidate, separately.");'
    )
    assert scan("Svc.cs", src) == [
        cs(
            "N.C.M.sb",
            (7, 10),
            "You are a translator. Keep the tone.\n\nTranslate into {0}.{text}",
            assembled=True,
            name="sb",
            path="Svc.cs",
        ),
        cs(
            "N.C.M.other",
            12,
            "A second builder is a second candidate, separately.",
            assembled=True,
            name="other",
            path="Svc.cs",
        ),
    ]


def test_string_builder_per_method() -> None:
    src = member(
        "    void A()\n"
        "    {\n"
        '        sb.AppendLine("First method writes this line of the prompt.");\n'
        "    }\n"
        "    void B()\n"
        "    {\n"
        '        sb.AppendLine("Second method writes another line of it.");\n'
        "    }"
    )
    assert [(c.symbol, c.line_start, c.text) for c in scan("Svc.cs", src)] == [
        ("N.C.A.sb", 6, "First method writes this line of the prompt.\n"),
        ("N.C.B.sb", 10, "Second method writes another line of it.\n"),
    ]


def test_string_builder_assigned_from_new() -> None:
    src = method(
        "        var sb = new StringBuilder()\n"
        '            .AppendLine("Created and appended in a single expression.");\n'
        '        sb.Append("Then appended again later on.");'
    )
    assert [(c.symbol, c.line_start, c.line_end, c.text) for c in scan("Svc.cs", src)] == [
        (
            "N.C.M.sb",
            6,
            8,
            "Created and appended in a single expression.\nThen appended again later on.",
        )
    ]


def test_string_builder_clear_or_new_starts_a_new_candidate() -> None:
    """A builder reused after Clear() or a fresh `new StringBuilder()` holds a new text."""
    src = method(
        "        var sb = new StringBuilder();\n"
        '        sb.AppendLine("First prompt built on this builder, line one.");\n'
        "        Send(sb.ToString());\n"
        "        sb.Clear();\n"
        '        sb.AppendLine("Second prompt after Clear, a different text.");\n'
        "        Send(sb.ToString());\n"
        "        sb = new StringBuilder();\n"
        '        sb.Append("Third prompt after a new builder was assigned.");\n'
        '        sb.Clear().Append("Fourth prompt, chained straight after Clear.");'
    )
    assert [(c.symbol, c.line_start, c.text) for c in scan("Svc.cs", src)] == [
        ("N.C.M.sb", 7, "First prompt built on this builder, line one.\n"),
        ("N.C.M.sb", 10, "Second prompt after Clear, a different text.\n"),
        ("N.C.M.sb", 13, "Third prompt after a new builder was assigned."),
        ("N.C.M.sb", 14, "Fourth prompt, chained straight after Clear."),
    ]


def test_string_builders_declared_in_sibling_scopes_stay_apart() -> None:
    src = method(
        "        if (brief)\n"
        "        {\n"
        "            var sb = new StringBuilder();\n"
        '            sb.Append("Brief variant of the prompt, one paragraph.");\n'
        "        }\n"
        "        else\n"
        "        {\n"
        "            var sb = new StringBuilder();\n"
        '            sb.Append("Detailed variant of the prompt, many paragraphs.");\n'
        "        }"
    )
    assert [(c.line_start, c.text) for c in scan("Svc.cs", src)] == [
        (9, "Brief variant of the prompt, one paragraph."),
        (14, "Detailed variant of the prompt, many paragraphs."),
    ]


def test_symbols_follow_namespaces_types_and_members() -> None:
    src = b"""var topLevel = "A top-level statement string that is long enough.";
namespace Outer.Inner
{
    public record Settings(string Name)
    {
        public Settings() : this("x")
        {
            var greeting = "Constructor local that is long enough to count.";
            string Local() => "Local function body that is long enough too.";
            Func<string> f = () => "Lambda body assigned to f, long enough as well.";
        }
    }
}
"""
    assert [(c.symbol, c.line_start) for c in scan("Program.cs", src)] == [
        ("topLevel", 1),
        ("Outer.Inner.Settings.Settings.greeting", 8),
        ("Outer.Inner.Settings.Settings.Local", 9),
        ("Outer.Inner.Settings.Settings.f", 10),
    ]


QUERIES = r"""namespace Data;
static class Queries
{
    public const string ByCustomer = "SELECT id, total FROM orders WHERE customer_id = @id";
    static readonly Regex Email = new(@"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$");
    const string Banner = "<div class=\"banner\"><p>Welcome back to the portal</p></div>";
}
"""


def test_sql_regex_html_are_still_returned() -> None:
    assert [(c.symbol, c.line_start, c.text) for c in scan("Q.cs", QUERIES.encode())] == [
        ("Data.Queries.ByCustomer", 4, "SELECT id, total FROM orders WHERE customer_id = @id"),
        ("Data.Queries.Email", 5, "^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$"),
        ("Data.Queries.Banner", 6, '<div class="banner"><p>Welcome back to the portal</p></div>'),
    ]
