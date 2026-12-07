"""Template variables of a prompt found in code (design §18.4): `{x}` placeholders (what the
scanner makes of interpolations, and str.format / String.Format fields) and `{{ x }}` Jinja."""

import pytest

from lite_prompt.template import analyze_code, placeholders


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Summarise {sourceDocument} for {reader}.", ["sourceDocument", "reader"]),
        ("Hello {user.name}, see {0} and {1:N2}.", ["user.name", "0", "1"]),
        ("Value {x!r} then {x} again", ["x"]),
        ("JS leftover ${topic} stays", ["topic"]),
        ('Return {"label": "a"} as JSON', []),  # a JSON example, not a placeholder
        ("{{ jinja }} is not single", []),
        ("escaped {{literal}} braces", []),
        ("{ spaced } and {} and {-1}", []),
    ],
)
def test_placeholders(text: str, expected: list[str]) -> None:
    assert placeholders(text) == expected


def test_code_prompt_without_placeholders_is_not_a_template() -> None:
    assert analyze_code("You are a helpful assistant. Answer briefly.") is None


def test_single_brace_placeholders_become_variables() -> None:
    got = analyze_code("Question: {question}\nContext: {ctx.text}\nAgain {question}")
    assert got is not None
    assert (got.variables, got.attributes, got.parse_error) == (
        ["ctx", "question"],
        ["ctx.text"],
        None,
    )


def test_jinja_and_single_braces_together() -> None:
    got = analyze_code("Hi {{ name }}, about {topic}: {% for h in hits %}{{ h.title }}{% endfor %}")
    assert got is not None
    assert got.variables == ["hits", "name", "topic"]
    assert got.attributes == ["hits[].title"]


def test_a_jinja_parse_error_is_reported() -> None:
    got = analyze_code("Hi {{ name }, about {topic}")
    assert got is not None
    assert got.parse_error is not None
    assert got.variables == []
