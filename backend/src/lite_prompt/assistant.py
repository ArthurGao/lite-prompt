"""The prompt assistant's state (design §20.4, §20.6, §20.9): who may cause a model call, how
many, and the answers kept.

- Served mode takes an access code (`codes`: name → code); local mode (`codes=None`) none. A
  code is trimmed and compared in constant time with every configured code. A wrong one counts
  against `bad_codes_per_ip_per_hour`; past it the address is refused for the hour, a correct
  code included, so the lockout never tells a guesser which guess was right.
- Order of checks for a button: code (`admit`, once per request, before the route reads the
  repository) → the allow-list (the route) → stored answer (returned with no budget spent; the
  data block is built only on a miss) → calls per address a minute (served mode) → the code's
  daily budget → the daily budget of everyone → two calls at most in flight → the model. A
  follow-up by `answer_id`: code → answer known → the same limits → the model. A budget taken
  for a call that is not made, or fails unbilled, is given back.
- Answers to a button on versions are stored in `<directory>/answers/<answer_id>.json` with the
  data block they were made from, so a follow-up rebuilds nothing; kept for good (the daily
  budget bounds their growth). An answer without a key (a draft, design §21.6) is neither read
  nor written. Follow-ups are never stored.
- Codes appear in no log line, response or file: logs name a code's name only. A failed call
  logs its exception type, never its text.
"""

import hmac
import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from lite_prompt import assist
from lite_prompt.assist import ROLE
from lite_prompt.contracts import AnswerModel, AssistAnswer, AssistResult, AssistTask
from lite_prompt.deploy_config import AssistConfig
from lite_prompt.errors import (
    AnswerNotFound,
    AssistBusy,
    AssistCodeInvalid,
    AssistFailed,
    AssistQuota,
    BadAssist,
)
from lite_prompt.review import (
    BUDGET_FILE,
    Clock,
    DailyBudget,
    _utc_now,
    _write_atomic,
    build_model_client,
)
from lite_prompt.visitors import HOUR, RateLimiter

if TYPE_CHECKING:
    from lite_model import Model, Provenance

log = logging.getLogger("lite_prompt.assistant")

LOCAL = "local"  # the name local mode's calls go under
MAX_FOLLOW_UP = 4_000  # characters of a follow-up's answer shown
MAX_IN_FLIGHT = 2  # model calls at once in this process
ANSWERS = "answers"
_ANSWER_ID = re.compile(r"[0-9a-f]{64}")


class StoredAnswer(BaseModel):
    """A stored answer: what the model was shown and what it said."""

    task: AssistTask
    block: dict[str, Any]
    truncated: list[str]  # the block's own `truncated`
    result: AssistResult
    model: AnswerModel

    def shown(self, answer_id: str, remaining: int, *, cached: bool) -> AssistAnswer:
        """The answer to a button, as the API returns it."""
        return AssistAnswer(
            answer_id=answer_id,
            task=self.task,
            cached=cached,
            truncated=self.truncated,
            model=self.model,
            remaining_today=remaining,
            result=self.result,
            text=None,
        )


@dataclass(frozen=True)
class Admitted:
    """A caller whose code `Assistant.admit` accepted: the code's name (LOCAL in local mode),
    and the address the per-address limit counts. `ask` and `ask_follow_up` take one, so neither
    is reachable without a checked code, and nothing checks it twice."""

    name: str
    client: str


@dataclass
class _Charge:
    """The budgets one model call took, in order (`Assistant._charge`)."""

    taken: list[tuple[DailyBudget, date]] = field(default_factory=list)
    billed: bool = False  # the endpoint answered and billed: nothing is given back

    def take(self, budget: DailyBudget, spent: str) -> None:
        day = budget.take_day()
        if day is None:
            raise AssistQuota(spent)
        self.taken.append((budget, day))


def _answer_model(provenance: "Provenance") -> AnswerModel:
    return AnswerModel(id=provenance.answered or provenance.requested, backend=provenance.backend)


class Assistant:
    """Codes, limits, budgets, stored answers and the model call of the prompt assistant."""

    def __init__(
        self,
        model: "Model",
        model_id: str,
        directory: Path,
        config: AssistConfig,
        codes: dict[str, str] | None,
        *,
        clock: Clock = _utc_now,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        """`model`: a lite-model `Model` with the role `prompt.assist`. `model_id`: what answers
        are stored under ("backend:model"). `codes`: name → code in served mode; None in local
        mode, where no code is needed and no per-address limit applies."""
        self._model = model
        self.model_id = model_id
        self.config = config
        # encoded once: every check compares bytes with every code
        self._codes = None if codes is None else {n: c.encode() for n, c in codes.items()}
        self._answers = directory / ANSWERS
        self._budget = DailyBudget(
            directory / BUDGET_FILE,
            config.calls_per_day,
            clock,
            spent="assistant: the daily budget of %d calls for everyone is spent until 00:00 UTC",
        )
        self._code_budgets = {
            name: DailyBudget(
                directory / f"budget-{name}.json",
                config.calls_per_code_per_day,
                clock,
                spent=f"assistant: code {name}'s daily budget of %d calls is spent until 00:00 UTC",
            )
            for name in codes or {}
        }
        per_minute, per_hour = config.calls_per_ip_per_minute, config.bad_codes_per_ip_per_hour
        self._per_address = RateLimiter(
            per_minute,
            60.0,
            message=f"too many assistant requests from this address (at most {per_minute} a "
            "minute); try again in a minute",
            clock=monotonic,
            error=AssistQuota,
        )
        self._wrong_codes = RateLimiter(
            per_hour,
            HOUR,
            message=f"too many wrong codes from this address (at most {per_hour} an hour); "
            "try again in an hour",
            clock=monotonic,
            error=AssistQuota,
        )
        self._slots = threading.BoundedSemaphore(MAX_IN_FLIGHT)

    @property
    def needs_code(self) -> bool:
        """Served mode: every call needs an access code; local mode: none."""
        return self._codes is not None

    # codes

    def admit(self, code: str | None, client: str) -> Admitted:
        """The caller of a code `code` from `client`, or LOCAL's in local mode; AssistCodeInvalid
        (counted against `client`) or AssistQuota (the address is locked out) otherwise."""
        if self._codes is None:
            return Admitted(LOCAL, client)
        if self._wrong_codes.full(client):
            raise AssistQuota(self._wrong_codes.message)
        submitted = (code or "").strip().encode()
        found = None
        for name, known in self._codes.items():  # every code, no early exit
            if hmac.compare_digest(submitted, known):
                found = name
        if found is None:
            self._wrong_codes.hit(client)
            log.info("assistant: a wrong code was refused")
            raise AssistCodeInvalid()
        return Admitted(found, client)

    def _remaining(self, name: str) -> int:
        budget = self._code_budgets.get(name)
        left = self._budget.remaining()
        return left if budget is None else min(left, budget.remaining())

    def check(self, code: str | None, client: str) -> tuple[str, int]:
        """The code's name and the calls it has left today (the smaller of its own budget and
        everyone's); local mode: ("local", everyone's)."""
        name = self.admit(code, client).name
        return name, self._remaining(name)

    # stored answers

    def answer(self, answer_id: str) -> StoredAnswer | None:
        """The stored answer `answer_id`, if any. An id that is not a sha256 hex is never
        looked up (it names a file); a file that cannot be read or does not validate counts as
        missing."""
        if not _ANSWER_ID.fullmatch(answer_id):
            return None
        try:
            raw = (self._answers / f"{answer_id}.json").read_text(encoding="utf-8")
            return StoredAnswer.model_validate_json(raw)
        except (OSError, ValueError):  # ValidationError is a ValueError
            return None

    def _store(self, answer_id: str, stored: StoredAnswer) -> None:
        """Keep an answer; one that cannot be written is still returned (the call was made and
        paid for), only not reused."""
        try:
            self._answers.mkdir(parents=True, exist_ok=True)
            _write_atomic(self._answers / f"{answer_id}.json", stored.model_dump(mode="json"))
        except OSError as exc:
            log.warning("assistant: an answer could not be stored (%s)", type(exc).__name__)

    # the call

    @contextmanager
    def _charge(self) -> Iterator[_Charge]:
        """Budgets taken inside are given back when the block raises, unless the call was billed;
        one that cannot be written does not stop the others or turn the request's own error
        into another."""
        charge = _Charge()
        try:
            yield charge
        except BaseException:
            if not charge.billed:
                for budget, day in charge.taken:
                    try:
                        budget.refund(day)
                    except OSError as exc:
                        log.warning(
                            "assistant: a budget could not be refunded (%s)", type(exc).__name__
                        )
            raise

    def _call[T](self, who: Admitted, make: Callable[[], T]) -> T:
        """Spend the limits for one model call, in order, and make it. A budget is given back
        when nothing was billed: the call was refused before it was made (a budget, busy), or it
        failed with no `usage` (lite-model's CallFailed: transport; or an error not from the
        model). A failure the endpoint answered and billed (lite-model's Truncated, EmptyReply,
        BadStructuredReply carry `usage`) keeps every budget spent: else a crafted input that
        makes the model refuse or overrun would be free."""
        if self._codes is not None:
            self._per_address.hit(who.client)
        with self._charge() as charge:
            code_budget = self._code_budgets.get(who.name)
            if code_budget is not None:
                charge.take(
                    code_budget,
                    f"the daily limit of this code ({code_budget.limit} calls) is spent; "
                    "it resets at 00:00 UTC",
                )
            charge.take(
                self._budget,
                f"the assistant's daily limit ({self._budget.limit} calls for everyone) is "
                "spent; it resets at 00:00 UTC",
            )
            if not self._slots.acquire(blocking=False):
                raise AssistBusy()
            try:
                return make()
            except Exception as exc:
                charge.billed = getattr(exc, "usage", None) is not None
                log.warning(
                    "assistant: the model call for %s failed (%s); %s",
                    who.name,
                    type(exc).__name__,
                    "it was billed, budgets stay spent" if charge.billed else "budgets refunded",
                )
                raise AssistFailed() from None
            finally:
                self._slots.release()

    def _follow_up(
        self,
        who: Admitted,
        answer_id: str,
        task: AssistTask,
        block: dict[str, Any],
        first: AssistResult,
        question: str,
        *,
        first_as_data: bool = False,
    ) -> AssistAnswer:
        shown = assist.messages(
            task, block, follow_up=(first, question), first_as_data=first_as_data
        )
        reply = self._call(who, lambda: self._model.text(ROLE, shown))
        log.info("assistant: a follow-up (%s) answered for %s", task, who.name)
        return AssistAnswer(
            answer_id=answer_id,
            task=task,
            cached=False,
            truncated=block["truncated"],
            model=_answer_model(reply.provenance),
            remaining_today=self._remaining(who.name),
            result=None,
            text=reply.text[:MAX_FOLLOW_UP],
        )

    def ask(
        self,
        who: Admitted,
        task: AssistTask,
        answer_key: str | None,
        block: Callable[[], dict[str, Any]],
        follow_up: tuple[AssistResult, str] | None = None,
    ) -> AssistAnswer:
        """Answer a button; the route checked its sides against the allow-list. `answer_key`:
        the answer's id (`assist.answer_id`) when every side is a version, so the answer is
        stored and reused; None for a draft: never read nor written. `block` builds the data
        block (`assist.data_block`), called only when no stored answer serves. `follow_up`:
        (the first answer, the question) for a follow-up whose first answer the request
        carries (a draft's): the model is shown it as data, never as its own turn; never
        stored."""
        if answer_key is not None and not _ANSWER_ID.fullmatch(answer_key):
            raise ValueError("answer_key must be a sha256 hex digest (assist.answer_id)")
        if answer_key is not None and follow_up is not None:
            raise ValueError("a follow-up the request carries is a draft's: it has no answer_key")
        if answer_key is not None:
            stored = self.answer(answer_key)
            if stored is not None and stored.task == task:
                log.info("assistant: a stored answer (%s) returned for %s", task, who.name)
                return stored.shown(answer_key, self._remaining(who.name), cached=True)
        data = block()
        own_id = answer_key or assist.answer_id(
            task, [json.dumps(data, ensure_ascii=False, sort_keys=True)], self.model_id
        )
        if follow_up is not None:
            first, question = follow_up
            return self._follow_up(who, own_id, task, data, first, question, first_as_data=True)
        shown = assist.messages(task, data)
        reply = self._call(who, lambda: self._model.structured(ROLE, shown, AssistResult))
        result = reply.value
        if task == "improve" and result.verdict is not None:
            result = result.model_copy(update={"verdict": None})
        record = StoredAnswer(
            task=task,
            block=data,
            truncated=data["truncated"],
            result=result,
            model=_answer_model(reply.provenance),
        )
        log.info("assistant: %s answered for %s", task, who.name)
        if answer_key is not None:
            self._store(answer_key, record)
        return record.shown(own_id, self._remaining(who.name), cached=False)

    def ask_follow_up(
        self, who: Admitted, task: AssistTask, answer_id: str, question: str
    ) -> AssistAnswer:
        """A follow-up question on a stored answer, by its id alone: the record holds the data
        block that passed the allow-list when it was made (design §20.9). `task` must be the
        answer's own: another is refused before any limit or budget."""
        stored = self.answer(answer_id)
        if stored is None:
            raise AnswerNotFound()
        if stored.task != task:
            raise BadAssist("this answer belongs to another task")
        return self._follow_up(who, answer_id, stored.task, stored.block, stored.result, question)


def build_assistant(
    config: AssistConfig, directory: Path, codes: dict[str, str] | None
) -> Assistant:
    """An Assistant over a lite-model client built from `config.models` (a ModelsConfig as a
    dict, validated with the deploy config), as `review.build_reviewer`: a bad
    one stops the start, never a later call, and its message names roles, backends and
    variables, never a value."""
    built = build_model_client(config.models, ROLE, "[assist]")
    return Assistant(built.model, built.model_id, directory, config, codes)
