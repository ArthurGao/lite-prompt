"""A prompt in code's id, `path#symbol[@n]` (design §18.4), parsed back into its parts."""

import pytest

from lite_prompt.code.identity import Key, parse_id, prompt_id


@pytest.mark.parametrize(
    ("pid", "parsed"),
    [
        ("app/llm.py#app.llm.SYSTEM", ("app/llm.py", ("app.llm.SYSTEM", None))),
        ("src/Svc.cs#Ns.Svc.Build.prompt@2", ("src/Svc.cs", ("Ns.Svc.Build.prompt", 2))),
        ("a.ts#x@y", ("a.ts", ("x@y", None))),  # `@` not followed by a number is the symbol's
    ],
)
def test_parse_id(pid: str, parsed: tuple[str, Key]) -> None:
    assert parse_id(pid) == parsed
    assert prompt_id(*parsed) == pid


@pytest.mark.parametrize("pid", ["prompts/a.j2", "#symbol", "app/llm.py#", "a.py#s@0", "a.py#@2"])
def test_not_a_code_id(pid: str) -> None:
    assert parse_id(pid) is None
