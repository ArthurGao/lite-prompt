"""Template variables (design §10, §15 P3). Templates are shaped like lite-rag's prompts, which use
the custom filters `material` and `attribute` and a host-registered global `context`."""

import pytest

from lite_prompt.contracts import CategoryDiff, ParseError, VariableDiff, Variables
from lite_prompt.template import analyze, compare, is_template

ANSWER_USER = """Sources:
{% for hit in hits %}
<{{ tag }} id="{{ loop.index }}" from="{{ context(hit) | attribute }}">
{{ hit.text | material(tag) }}
</{{ tag }}>
{% endfor %}

Question: {{ question }}
"""

ROUTE_USER = """{%- set links = "the links between named things" -%}
Retrieval modes offered:
{% for mode in modes %}
{%- if mode == "vector" %}
- vector: semantic similarity.
{%- elif mode == "hybrid" and "graph" in hybrid_paths %}
- hybrid: {{ hybrid_paths | join(" + ") }} fused, including {{ links }}.
{%- endif %}
{%- endfor %}

<{{ tag }} kind="question">
{{ question | material(tag) }}
</{{ tag }}>
"""


def _vars(
    variables: list[str],
    attributes: list[str] | None = None,
    references: list[str] | None = None,
    dynamic: int = 0,
    filters: list[str] | None = None,
) -> Variables:
    return Variables(
        variables=variables,
        attributes=attributes or [],
        references=references or [],
        dynamic_references=dynamic,
        filters=filters or [],
        parse_error=None,
    )


def _cat(
    added: list[str] | None = None,
    removed: list[str] | None = None,
    unchanged: list[str] | None = None,
) -> CategoryDiff:
    return CategoryDiff(added=added or [], removed=removed or [], unchanged=unchanged or [])


# --- is_template


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("prompts/a.j2", "plain text", True),
        ("prompts/a.jinja", "plain text", True),
        ("prompts/a.jinja2", "plain text", True),
        ("prompts/A.J2", "plain text", True),
        ("prompts/a.md", "Hello {{ name }}", True),
        ("prompts/a.md", "{% if x %}x{% endif %}", True),
        ("prompts/a.txt", "plain { text } with {braces}", False),
        ("prompts/a.j2.md", "plain text", False),
    ],
)
def test_is_template(path: str, text: str, expected: bool) -> None:
    assert is_template(path, text) is expected


# --- analyze


def test_lite_rag_answer_template_with_custom_filters_parses() -> None:
    assert analyze(ANSWER_USER) == _vars(
        ["context", "hits", "question", "tag"],
        attributes=["hits[].text"],
        filters=["attribute", "material"],
    )


def test_lite_rag_route_template_binds_set_and_loop_variables() -> None:
    assert analyze(ROUTE_USER) == _vars(
        ["hybrid_paths", "modes", "question", "tag"], filters=["join", "material"]
    )


def test_use_before_set_is_a_variable_and_use_after_is_not() -> None:
    assert analyze("{{ x }}{% set x = 1 %}{{ x }}{% set y = 2 %}{{ y }}") == _vars(["x"])


def test_set_inside_a_loop_does_not_leak_but_set_inside_if_does() -> None:
    text = (
        "{% for i in xs %}{% set q = 1 %}{% endfor %}{{ q }}"
        "{% if c %}{% set r = 1 %}{% endif %}{{ r }}"
    )
    assert analyze(text) == _vars(["c", "q", "xs"])


def test_loop_variable_is_not_bound_in_the_else_branch() -> None:
    assert analyze("{% for h in hs %}{{ h }}{% else %}{{ h }}{% endfor %}") == _vars(["h", "hs"])


def test_nested_loop_attributes_are_reported_against_the_outer_iterable() -> None:
    text = "{% for hit in hits %}{% for t in hit.tags %}{{ t.name }}{% endfor %}{% endfor %}"
    assert analyze(text) == _vars(["hits"], attributes=["hits[].tags", "hits[].tags[].name"])


def test_attribute_chains_report_the_longest_chain_and_subscripts() -> None:
    text = '{{ cfg.a.b }}{{ hits[0]["title"] }}{{ d[k] }}{{ rows[:3] }}'
    assert analyze(text) == _vars(
        ["cfg", "d", "hits", "k", "rows"], attributes=["cfg.a.b", "hits[].title"]
    )


def test_tuple_loop_targets_and_loop_object_are_bound() -> None:
    text = "{% for k, v in d.items() %}{{ k }}={{ v.x }} {{ loop.index }}{% endfor %}"
    assert analyze(text) == _vars(["d"], attributes=["d.items"])


def test_macro_arguments_caller_and_name_are_bound() -> None:
    text = (
        '{% macro row(item, sep=",") %}{{ item.name }}{{ sep }}{{ caller() }}{{ extra }}'
        "{{ varargs }}{% endmacro %}{{ row(x) }}"
    )
    assert analyze(text) == _vars(["extra", "x"])


def test_with_values_are_evaluated_outside_and_targets_bound_inside() -> None:
    assert analyze("{% with a = b, c = a %}{{ a }}{{ c }}{% endwith %}{{ a }}") == _vars(["a", "b"])


def test_namespace_and_builtin_globals_are_not_variables() -> None:
    text = (
        "{% set ns = namespace(n=0) %}{% for x in range(3) %}{% set ns.n = ns.n + 1 %}"
        "{% endfor %}{{ ns.n }}{{ lipsum() }}"
    )
    assert analyze(text) == _vars([])


def test_filter_blocks_assign_blocks_and_tests() -> None:
    text = (
        "{% filter upper %}{{ a }}{% endfilter %}{% set y | trim %}{{ z }}{% endset %}{{ y }}"
        "{% if w is defined %}{% endif %}"
    )
    assert analyze(text) == _vars(["a", "w", "z"], filters=["trim", "upper"])


def test_references_constant_and_dynamic() -> None:
    text = (
        '{% extends "base.j2" %}{% import "macros.j2" as m %}{% from "forms.j2" import f as g, h %}'
        '{% include "footer.j2" %}{% include name ~ ".j2" %}{% include ["a.j2", other] %}'
        "{{ m.x }}{{ g() }}{{ h() }}"
    )
    assert analyze(text) == _vars(
        ["name", "other"],
        references=["a.j2", "base.j2", "footer.j2", "forms.j2", "macros.j2"],
        dynamic=2,
    )


def test_trans_tag_is_a_parse_error_with_its_line() -> None:
    assert analyze("Hello\n{% trans %}hi{% endtrans %}\n") == Variables(
        variables=[],
        attributes=[],
        references=[],
        dynamic_references=0,
        filters=[],
        parse_error=ParseError(line=2, message="Encountered unknown tag 'trans'."),
    )


def test_syntax_error_is_a_parse_error() -> None:
    result = analyze("a\nb\n{{ x | }}")
    assert result.parse_error is not None
    assert result.parse_error.line == 3
    assert result.variables == []


# --- compare


def test_compare_added_and_removed_variable() -> None:
    left = analyze("Answer {{ question }} for {{ user }}.")
    right = analyze("Answer for {{ user }} in {{ language }}.")
    assert compare(left, right) == VariableDiff(
        variables=_cat(added=["language"], removed=["question"], unchanged=["user"]),
        attributes=_cat(),
        references=_cat(),
        filters=_cat(),
        left_error=None,
        right_error=None,
    )


def test_compare_new_attribute_on_a_loop_variable() -> None:
    right = ANSWER_USER.replace("{{ hit.text", "{{ hit.title }}\n{{ hit.text")
    diff = compare(analyze(ANSWER_USER), analyze(right))
    assert diff is not None
    assert diff.attributes == _cat(added=["hits[].title"], unchanged=["hits[].text"])
    assert diff.variables == _cat(unchanged=["context", "hits", "question", "tag"])


def test_compare_include_added() -> None:
    diff = compare(analyze("{{ a }}"), analyze('{{ a }}{% include "footer.j2" %}'))
    assert diff is not None
    assert diff.references == _cat(added=["footer.j2"])


def test_compare_parse_error_side() -> None:
    diff = compare(analyze("{% trans %}x{% endtrans %}"), analyze("{{ a | upper }}"))
    assert diff == VariableDiff(
        variables=_cat(added=["a"]),
        attributes=_cat(),
        references=_cat(),
        filters=_cat(added=["upper"]),
        left_error=ParseError(line=1, message="Encountered unknown tag 'trans'."),
        right_error=None,
    )


def test_compare_with_a_side_that_is_not_a_template() -> None:
    diff = compare(None, analyze("{{ a }}"))
    assert diff is not None
    assert diff.variables == _cat(added=["a"])
    assert compare(None, None) is None
