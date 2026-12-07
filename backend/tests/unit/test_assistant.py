"""The assistant's state (design §20.4, §20.6, §20.9): access codes, the wrong-code lockout, the
per-address limit, the per-code and global daily budgets, the busy cap, the answer store and the
model call. The model is lite-model's FakeModel: no test calls a model or the network."""

import hmac
import json
import logging
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from lite_model import BadStructuredReply, CallFailed, Truncated, Usage
from lite_model.testing import FakeCall, FakeModel

from lite_prompt.assist import ROLE
from lite_prompt.assistant import Assistant
from lite_prompt.contracts import AssistResult
from lite_prompt.deploy_config import AssistConfig
from lite_prompt.errors import (
    AnswerNotFound,
    AssistBusy,
    AssistCodeInvalid,
    AssistFailed,
    AssistQuota,
    LitePromptError,
)
from tests.review_helpers import Clock

OWNER = "owner-code-0123456789abcdef"
HIRING = "hiring-code-ABCDEFGHIJ0123"
CODES = {"owner": OWNER, "hm": HIRING}
IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"
MODEL_ID = "fake:fake-model"
BLOCK: dict[str, Any] = {
    "text": "Hello {{ name }}.",
    "variables": None,
    "tokens": 5,
    "truncated": [],
}
RESULT = {
    "verdict": None,
    "summary": "Say who the reader is.",
    "issues": [{"severity": "medium", "quote": "Hello", "problem": "Vague.", "fix": "Name it."}],
    "suggestions": ["Add the audience."],
    "rewrite": "Hello {{ name }}, reader.",
}
FAILURE_TEXT = "upstream said: the tenant's confidential ledger"


class Monotonic:
    """A monotonic clock the test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def answering(call: FakeCall) -> Any:
    """A structured answer for a button, a text answer for a follow-up."""
    return RESULT if call.schema is not None else "Follow-up answer."


def config(**over: Any) -> AssistConfig:
    return AssistConfig.model_validate({"models": {"backend": "ollama", "model": "m"}, **over})


class Setup:
    def __init__(
        self,
        tmp_path: Path,
        *,
        script: Any = answering,
        codes: dict[str, str] | None = CODES,
        **limits: Any,
    ) -> None:
        self.model = FakeModel(**{ROLE: script})
        self.clock = Clock()
        self.mono = Monotonic()
        self.directory = tmp_path / "assist"
        self.config = config(**limits)
        self.codes = codes
        self.assistant = self.build(self.model)

    def build(self, model: FakeModel) -> Assistant:
        return Assistant(
            model,
            MODEL_ID,
            self.directory,
            self.config,
            self.codes,
            clock=self.clock,
            monotonic=self.mono,
        )

    def ask(
        self,
        code: str | None = OWNER,
        client: str = IP,
        key: str | None = "a" * 64,
        task: Any = "improve",
    ) -> Any:
        return self.assistant.ask(self.assistant.admit(code, client), task, key, lambda: BLOCK)

    def calls(self, name: str = "budget.json") -> int:
        path = self.directory / name
        if not path.exists():
            return 0
        calls: int = json.loads(path.read_text())["calls"]
        return calls


def key(n: int) -> str:
    return f"{n:064x}"


@contextmanager
def raises(error: type[LitePromptError], status: int, code: str) -> Iterator[Any]:
    """pytest.raises, then the error's HTTP status and code are checked."""
    with pytest.raises(error) as info:
        yield info
    assert (info.value.status, info.value.code) == (status, code)


# codes


def test_local_needs_no_code(tmp_path: Path) -> None:
    s = Setup(tmp_path, codes=None)
    assert s.assistant.check(None, "127.0.0.1") == ("local", 100)
    first = s.ask(code=None, client="127.0.0.1")
    assert first.remaining_today == 99
    assert first.result == AssistResult.model_validate(RESULT)
    s.ask(code="anything at all", client="127.0.0.1", key=key(2))  # a code is ignored locally
    assert len(s.model.calls) == 2
    assert s.calls() == 2
    assert sorted(p.name for p in s.directory.glob("budget*.json")) == ["budget.json"]
    assert s.assistant.check("whatever", "127.0.0.1") == ("local", 98)


def test_local_mode_has_no_address_limit(tmp_path: Path) -> None:
    s = Setup(tmp_path, codes=None)
    for n in range(8):  # past calls_per_ip_per_minute = 5
        s.ask(code=None, client="127.0.0.1", key=key(n))
    assert len(s.model.calls) == 8


def test_check_names_the_code_and_what_is_left(tmp_path: Path) -> None:
    s = Setup(tmp_path, calls_per_code_per_day=3, calls_per_day=100)
    assert s.assistant.check(HIRING, IP) == ("hm", 3)
    s.ask(code=HIRING)
    assert s.assistant.check(HIRING, IP) == ("hm", 2)
    assert s.assistant.check(OWNER, IP) == ("owner", 3)
    s2 = Setup(tmp_path / "two", calls_per_code_per_day=30, calls_per_day=2)
    s2.ask(code=OWNER)
    assert s2.assistant.check(HIRING, IP) == ("hm", 1)  # the global budget is the smaller


def test_wrong_code_403_then_lockout(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    for n in range(10):
        with raises(AssistCodeInvalid, 403, "assist_code_invalid") as err:
            s.assistant.check(f"wrong-{n}", IP)
        assert err.value.public() == "this assistant code is not valid"
    with raises(AssistQuota, 429, "assist_quota") as err:
        s.assistant.check("wrong-10", IP)
    assert "wrong codes" in err.value.public()
    assert "an hour" in err.value.public()
    # locked for the hour: a correct code from that address is refused too (else the lockout
    # would tell a guesser which guess was right), and the ask route is locked the same way
    with raises(AssistQuota, 429, "assist_quota"):
        s.assistant.check(OWNER, IP)
    with raises(AssistQuota, 429, "assist_quota"):
        s.ask(code=OWNER)
    assert s.assistant.check(OWNER, OTHER_IP) == ("owner", 30)  # other addresses are not
    s.mono.now += 3601
    assert s.assistant.check(OWNER, IP) == ("owner", 30)
    assert s.model.calls == []


def test_a_missing_or_wrong_code_on_ask_is_403_with_no_call(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    for code in (None, "", "   ", OWNER[:-1], OWNER + "x"):
        with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
            s.ask(code=code)
    assert s.model.calls == []
    assert s.calls() == 0
    assert s.calls("budget-owner.json") == 0
    for n in range(5):  # they counted as wrong codes: five more reach the limit of ten
        with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
            s.assistant.check(f"wrong-{n}", IP)
    with raises(AssistQuota, 429, "assist_quota"):
        s.assistant.check("wrong-5", IP)


def test_correct_codes_do_not_count_as_wrong(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    for _ in range(25):
        s.assistant.check(OWNER, IP)
    for n in range(10):
        with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
            s.assistant.check(f"wrong-{n}", IP)


def test_code_trimmed(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    assert s.assistant.check(f"  {HIRING}\n", IP) == ("hm", 30)
    assert s.ask(code=f"\t{OWNER} \r\n").result is not None


def test_a_non_ascii_code_is_just_wrong(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
        s.assistant.check("ключ-" + OWNER, IP)


def test_compare_digest_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[bytes, bytes]] = []
    real: Callable[[bytes, bytes], bool] = hmac.compare_digest

    def recording(a: bytes, b: bytes) -> bool:
        seen.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", recording)  # as `assistant` calls it
    s = Setup(tmp_path)
    assert s.assistant.check(OWNER, IP) == ("owner", 30)
    # compared with every configured code, the first match included: no early exit
    assert sorted(b for _, b in seen) == sorted(c.encode() for c in CODES.values())
    assert all(a == OWNER.encode() for a, _ in seen)


# order of checks, cache and budgets


def test_order_cache_hit_spends_nothing(tmp_path: Path) -> None:
    s = Setup(tmp_path, calls_per_ip_per_minute=1)
    first = s.ask()
    assert first.cached is False
    assert (s.calls(), s.calls("budget-owner.json")) == (1, 1)
    second = s.ask(code=HIRING)  # another code, the same versions: everyone sees one answer
    assert second.cached is True
    assert second.result == first.result
    assert second.answer_id == first.answer_id == "a" * 64
    assert second.model == first.model
    assert len(s.model.calls) == 1
    assert (s.calls(), s.calls("budget-owner.json"), s.calls("budget-hm.json")) == (1, 1, 0)
    assert second.remaining_today == 30  # hm's own budget is untouched
    # the per-address limit (1 a minute) is past, yet a cache hit is still answered
    assert s.ask().cached is True


def test_a_stored_answer_builds_no_data_block(tmp_path: Path) -> None:
    """The diff and the rest of the block are built only on a miss (design §20.9): a stored
    answer is returned without them."""
    s = Setup(tmp_path)
    s.ask()
    built: list[int] = []

    def block() -> dict[str, Any]:
        built.append(1)
        return BLOCK

    who = s.assistant.admit(HIRING, IP)
    assert s.assistant.ask(who, "improve", "a" * 64, block).cached is True
    assert built == []
    assert s.assistant.ask(who, "improve", key(1), block).cached is False
    assert built == [1]


def test_cache_hit_still_needs_a_valid_code(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    s.ask()
    with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
        s.ask(code="not-a-code-at-all-000000")


def test_a_stored_answer_survives_a_restart(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    first = s.ask(task="review_change")
    stored = json.loads((s.directory / "answers" / f"{'a' * 64}.json").read_text())
    assert stored == {
        "task": "review_change",
        "block": BLOCK,
        "truncated": [],
        "result": RESULT,
        "model": {"id": "fake-model", "backend": "fake"},
    }
    again = FakeModel(**{ROLE: AssertionError("must not be called")})
    s.assistant = s.build(again)
    assert s.ask(task="review_change").result == first.result
    assert again.calls == []


def test_answers_without_a_key_are_never_stored(tmp_path: Path) -> None:
    """A draft's answer (design §21.6): no store read, no store write."""
    s = Setup(tmp_path)
    s.ask(key="a" * 64)  # a stored answer exists, but a keyless ask never reads the store
    first = s.ask(key=None)
    second = s.ask(key=None)
    assert (first.cached, second.cached) == (False, False)
    assert len(s.model.calls) == 3
    assert [p.name for p in (s.directory / "answers").iterdir()] == [f"{'a' * 64}.json"]
    assert len(first.answer_id) == 64
    assert s.assistant.answer(first.answer_id) is None
    # even a record under the keyless answer's own id is never read
    record = json.loads((s.directory / "answers" / f"{'a' * 64}.json").read_text())
    (s.directory / "answers" / f"{first.answer_id}.json").write_text(json.dumps(record))
    assert s.ask(key=None).cached is False
    assert len(s.model.calls) == 4


def test_an_answer_key_that_is_not_a_sha256_is_refused_before_anything(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    for bad in ("../escape", "A" * 64, "a" * 65):
        with pytest.raises(ValueError, match="answer_key"):
            s.ask(key=bad)
    assert s.model.calls == []
    assert not s.directory.exists()  # no budget, no file


def test_an_answer_that_cannot_be_stored_is_still_returned(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    s = Setup(tmp_path)
    s.directory.mkdir(parents=True)
    (s.directory / "answers").write_text("a file where the directory goes")
    with caplog.at_level(logging.WARNING, logger="lite_prompt"):
        got = s.ask()
    assert got.result == AssistResult.model_validate(RESULT)
    assert (s.calls(), got.remaining_today) == (1, 29)  # the call was made: it stays spent
    assert [r.getMessage() for r in caplog.records] == [
        "assistant: an answer could not be stored (FileExistsError)"
    ]


def test_a_stored_answer_of_another_task_is_a_miss(tmp_path: Path) -> None:
    s = Setup(tmp_path, script=[{**RESULT, "verdict": "mixed"}, RESULT])
    s.ask(task="review_change")
    got = s.ask(task="improve")  # the same key, another task: never the other task's answer
    assert got.cached is False
    assert got.task == "improve"
    assert len(s.model.calls) == 2
    assert s.ask(task="improve").cached is True


def test_an_unreadable_stored_answer_is_asked_again(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    (s.directory / "answers").mkdir(parents=True)
    (s.directory / "answers" / f"{'a' * 64}.json").write_text("{not json")
    assert s.ask().cached is False
    assert len(s.model.calls) == 1
    assert s.ask().cached is True


def test_improve_answers_carry_no_verdict(tmp_path: Path) -> None:
    s = Setup(tmp_path, script={**RESULT, "verdict": "good"})
    assert s.ask(task="improve").result.verdict is None
    assert s.ask(task="review_change", key=key(1)).result.verdict == "good"


def test_ip_limit_then_reset(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    for n in range(5):
        s.ask(key=key(n))
    with raises(AssistQuota, 429, "assist_quota") as err:
        s.ask(key=key(5))
    assert "this address" in err.value.public()
    assert "5 a minute" in err.value.public()
    assert (s.calls(), s.calls("budget-owner.json")) == (5, 5)  # the refused one took nothing
    s.ask(client=OTHER_IP, key=key(6))
    s.mono.now += 61
    s.ask(key=key(7))
    assert len(s.model.calls) == 7


def test_code_budget_then_next_day(tmp_path: Path) -> None:
    s = Setup(tmp_path, calls_per_code_per_day=2, calls_per_ip_per_minute=100)
    s.ask(key=key(1))
    s.ask(key=key(2))
    with raises(AssistQuota, 429, "assist_quota") as err:
        s.ask(key=key(3))
    assert "this code" in err.value.public()
    assert "00:00 UTC" in err.value.public()
    assert s.calls() == 2  # the global budget was not taken for it
    assert s.ask(code=HIRING, key=key(4)).remaining_today == 1  # other codes go on
    s.clock.now += timedelta(days=1)
    assert s.ask(key=key(5)).remaining_today == 1
    assert len(s.model.calls) == 4


def test_global_budget_across_codes(tmp_path: Path) -> None:
    s = Setup(tmp_path, calls_per_day=3, calls_per_ip_per_minute=100)
    s.ask(code=OWNER, key=key(1))
    s.ask(code=OWNER, key=key(2))
    assert s.ask(code=HIRING, key=key(3)).remaining_today == 0
    with raises(AssistQuota, 429, "assist_quota") as err:
        s.ask(code=HIRING, key=key(4))
    assert "for everyone" in err.value.public()
    assert "00:00 UTC" in err.value.public()
    # the code's budget taken before the global one refused is given back
    assert (s.calls(), s.calls("budget-hm.json"), s.calls("budget-owner.json")) == (3, 1, 2)
    assert len(s.model.calls) == 3
    s.clock.now += timedelta(days=1)
    s.ask(code=HIRING, key=key(4))


def test_failed_call_refunds(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    s = Setup(tmp_path, script=[CallFailed(FAILURE_TEXT), RESULT])
    with caplog.at_level(logging.DEBUG, logger="lite_prompt"):
        with raises(AssistFailed, 502, "assist_failed") as err:
            s.ask()
    assert err.value.public() == "the model did not answer, try again"
    assert err.value.__cause__ is None and err.value.__suppress_context__
    assert (s.calls(), s.calls("budget-owner.json")) == (0, 0)
    assert s.assistant.answer("a" * 64) is None
    failures = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert failures == ["assistant: the model call for owner failed (CallFailed); budgets refunded"]
    assert "ledger" not in caplog.text
    assert all(r.exc_info is None for r in caplog.records)
    assert s.ask().cached is False  # the next ask calls again
    assert (s.calls(), s.calls("budget-owner.json")) == (1, 1)


def test_a_reply_the_fake_cannot_validate_fails_and_refunds(tmp_path: Path) -> None:
    """FakeModel's own pydantic error carries no `usage`: nothing was billed, so it refunds."""
    s = Setup(tmp_path, script={"verdict": "great", "summary": "s"})
    with raises(AssistFailed, 502, "assist_failed"):
        s.ask()
    assert (s.calls(), s.calls("budget-owner.json")) == (0, 0)
    assert list(s.directory.glob("answers/*")) == []


def test_a_transport_failure_refunds(tmp_path: Path) -> None:
    s = Setup(tmp_path, script=CallFailed("role prompt.assist failed: APIConnectionError"))
    with raises(AssistFailed, 502, "assist_failed"):
        s.ask()
    assert (s.calls(), s.calls("budget-owner.json")) == (0, 0)


@pytest.mark.parametrize(
    "billed",
    [
        BadStructuredReply("off the schema", usage=Usage(input=900, output=40)),
        Truncated("cut at max_tokens", usage=Usage(input=900, output=4096)),
    ],
    ids=["bad-structured-reply", "truncated"],
)
def test_a_billed_failure_keeps_the_budgets_spent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, billed: Exception
) -> None:
    """The endpoint answered and the answer was refused: billed all the same, so a crafted input
    that makes the model refuse or overrun is not free (lite-model `ModelError.usage`)."""
    s = Setup(tmp_path, script=billed)
    with caplog.at_level(logging.WARNING, logger="lite_prompt"):
        with raises(AssistFailed, 502, "assist_failed") as err:
            s.ask()
    assert err.value.public() == "the model did not answer, try again"
    assert (s.calls(), s.calls("budget-owner.json")) == (1, 1)
    assert [r.getMessage() for r in caplog.records] == [
        f"assistant: the model call for owner failed ({type(billed).__name__}); it was billed, "
        "budgets stay spent"
    ]
    assert list(s.directory.glob("answers/*")) == []


def test_a_failed_refund_does_not_stop_the_others(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    s = Setup(tmp_path)

    def break_the_code_budget(call: FakeCall) -> Any:
        lock = s.directory / "budget-owner.json.lock"  # its next open fails: IsADirectoryError
        lock.unlink()
        lock.mkdir()
        raise CallFailed("role prompt.assist failed: APIConnectionError")

    s.assistant = s.build(FakeModel(**{ROLE: break_the_code_budget}))
    with caplog.at_level(logging.WARNING, logger="lite_prompt"):
        with raises(AssistFailed, 502, "assist_failed"):  # not a 500
            s.ask()
    assert (s.calls(), s.calls("budget-owner.json")) == (0, 1)  # everyone's refunded all the same
    assert "assistant: a budget could not be refunded (IsADirectoryError)" in [
        r.getMessage() for r in caplog.records
    ]


def test_busy(tmp_path: Path) -> None:
    release, two_started = threading.Event(), threading.Event()
    started: list[int] = []
    lock = threading.Lock()

    def slow(call: FakeCall) -> Any:
        with lock:
            started.append(1)
            if len(started) == 2:
                two_started.set()
        assert release.wait(5)
        return RESULT

    s = Setup(tmp_path, script=slow)
    answers: list[Any] = []
    threads = [
        threading.Thread(target=lambda n=n: answers.append(s.ask(key=key(n)))) for n in range(2)
    ]
    try:
        for t in threads:
            t.start()
        assert two_started.wait(5)
        with raises(AssistBusy, 429, "assist_busy") as err:
            s.ask(code=HIRING, key=key(9))
        assert "try again" in err.value.public()
        assert s.calls("budget-hm.json") == 0  # refunded
        assert s.calls() == 2
    finally:
        release.set()
        for t in threads:
            t.join(5)
    assert len(answers) == 2
    s.ask(code=HIRING, key=key(9))  # the slots are free again
    assert len(s.model.calls) == 3


# follow-ups


def test_follow_up_by_answer_id_after_a_restart(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    first = s.ask(task="review_change")
    model = FakeModel(**{ROLE: "Because " + "w" * 5000})
    s.assistant = s.build(model)  # a new process: the record alone carries the data block
    got = s.assistant.ask_follow_up(
        s.assistant.admit(OWNER, IP), "review_change", first.answer_id, "Why?"
    )
    assert got.answer_id == first.answer_id
    assert got.task == "review_change"
    assert got.result is None
    assert got.text == ("Because " + "w" * 5000)[:4000]
    assert got.cached is False
    shown = model.calls[0]
    assert shown.schema is None  # text(), not structured()
    assert [m.role for m in shown.messages] == ["system", "user", "assistant", "user"]
    assert json.loads(shown.messages[1].content.split("\n", 1)[1]) == BLOCK
    assert json.loads(shown.messages[2].content) == RESULT
    assert shown.messages[3].content == "Why?"
    assert (s.calls(), s.calls("budget-owner.json")) == (2, 2)  # follow-ups are not cached


def test_follow_up_on_an_unknown_answer(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    record = {"task": "improve", "block": BLOCK, "truncated": [], "result": RESULT}
    record["model"] = {"id": "m", "backend": "b"}
    (s.directory / "answers").mkdir(parents=True)
    (s.directory / "outside.json").write_text(json.dumps(record))  # a whole record, not an id
    (s.directory / "answers" / f"{'A' * 64}.json").write_text(json.dumps(record))
    for answer_id in ("b" * 64, "../outside", "A" * 64, "a" * 63, ""):
        with raises(AnswerNotFound, 404, "answer_not_found"):
            s.assistant.ask_follow_up(s.assistant.admit(OWNER, IP), "improve", answer_id, "Why?")
        assert s.assistant.answer(answer_id) is None
    assert s.model.calls == []
    assert (s.calls(), s.calls("budget-owner.json")) == (0, 0)


def test_follow_up_checks_the_code_first(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    with raises(AssistCodeInvalid, 403, "assist_code_invalid"):
        s.assistant.ask_follow_up(s.assistant.admit("not-a-code", IP), "improve", "b" * 64, "Why?")


def test_follow_up_spends_the_budgets_and_refunds_a_failure(tmp_path: Path) -> None:
    s = Setup(tmp_path, script=[RESULT, CallFailed(FAILURE_TEXT)], calls_per_code_per_day=2)
    first = s.ask()
    with raises(AssistFailed, 502, "assist_failed"):
        s.assistant.ask_follow_up(s.assistant.admit(OWNER, IP), "improve", first.answer_id, "Why?")
    assert s.calls("budget-owner.json") == 1


def test_a_draft_follow_up_resends_the_first_answer(tmp_path: Path) -> None:
    s = Setup(tmp_path)
    result = AssistResult.model_validate(RESULT)
    block = {**BLOCK, "truncated": ["text"]}
    who = s.assistant.admit(OWNER, IP)
    got = s.assistant.ask(who, "improve", None, lambda: block, follow_up=(result, "Why?"))
    assert got.text == "Follow-up answer."
    assert got.truncated == ["text"]
    assert got.result is None
    # the first answer came from the page: data inside the block, not the assistant's turn
    shown = s.model.calls[0].messages
    assert [m.role for m in shown] == ["system", "user", "user"]
    assert json.loads(shown[1].content.split("\n", 1)[1])["first_answer"] == result.model_dump(
        mode="json"
    )
    assert not (s.directory / "answers").exists()


# codes never leave the environment


def test_no_code_in_logs(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    s = Setup(tmp_path, script=[RESULT, CallFailed(OWNER), "text"], calls_per_code_per_day=2)
    outputs: list[str] = []
    with caplog.at_level(logging.DEBUG):
        outputs.append(repr(s.assistant.check(OWNER, IP)))
        first = s.ask()
        outputs.append(first.model_dump_json())
        outputs.append(s.ask(code=HIRING).model_dump_json())  # cache hit
        with raises(AssistFailed, 502, "assist_failed") as failed:
            s.ask(key=key(1))
        outputs.append(failed.value.public())
        outputs.append(
            s.assistant.ask_follow_up(
                s.assistant.admit(OWNER, IP), "improve", first.answer_id, "?"
            ).model_dump_json()
        )
        with raises(AssistQuota, 429, "assist_quota") as spent:
            s.ask(key=key(2))
        outputs.append(spent.value.public())
        for n in range(11):
            try:
                s.assistant.check(OWNER[:-2] + f"{n:02d}", OTHER_IP)
            except LitePromptError as exc:
                outputs.append(exc.public())
    assert caplog.records  # the paths above do log: names, never codes
    for code in CODES.values():
        assert code not in caplog.text
        assert code[:12] not in caplog.text
        assert all(code not in out for out in outputs)
        for path in s.directory.rglob("*"):
            if path.is_file():
                assert code not in path.read_text()
    assert "owner" in caplog.text


def test_no_code_in_logs_on_refusals_and_a_store_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The refusal paths log too (the global budget's warning names a code's budget by name):
    busy, the global quota, the per-address quota, and an answer that cannot be stored."""
    outputs: list[str] = []
    with caplog.at_level(logging.DEBUG):
        # an answer that cannot be stored
        s = Setup(tmp_path / "store")
        s.directory.mkdir(parents=True)
        (s.directory / "answers").write_text("a file where the directory goes")
        outputs.append(s.ask().model_dump_json())
        # the global quota, then the code's own
        spent = Setup(tmp_path / "spent", calls_per_day=1, calls_per_code_per_day=1)
        spent.ask(code=OWNER, key=key(1))
        for code in (HIRING, OWNER):
            with raises(AssistQuota, 429, "assist_quota") as err:
                spent.ask(code=code, key=key(2))
            outputs.append(err.value.public())
        # the per-address quota
        limited = Setup(tmp_path / "limited", calls_per_ip_per_minute=1)
        limited.ask(key=key(1))
        with raises(AssistQuota, 429, "assist_quota") as err:
            limited.ask(code=HIRING, key=key(2))
        outputs.append(err.value.public())
        # busy
        release, started = threading.Event(), threading.Event()

        def slow(call: FakeCall) -> Any:
            started.set()
            assert release.wait(5)
            return RESULT

        busy = Setup(tmp_path / "busy", script=slow)
        busy.assistant._slots = threading.BoundedSemaphore(1)
        thread = threading.Thread(target=lambda: busy.ask(key=key(1)))
        thread.start()
        try:
            assert started.wait(5)
            with raises(AssistBusy, 429, "assist_busy") as err:
                busy.ask(code=HIRING, key=key(2))
            outputs.append(err.value.public())
        finally:
            release.set()
            thread.join(5)
    messages = [r.getMessage() for r in caplog.records]
    assert "assistant: an answer could not be stored (FileExistsError)" in messages
    assert any("is spent until 00:00 UTC" in m for m in messages)  # the budgets' warnings
    for code in CODES.values():
        assert code not in caplog.text
        assert code[:12] not in caplog.text
        assert all(code not in out for out in outputs)
        for path in tmp_path.rglob("*"):
            if path.is_file():
                assert code not in path.read_text()
