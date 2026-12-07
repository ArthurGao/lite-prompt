"""Shared pieces of the model review's tests (design §18.3): a settable clock and what a
FakeModel call showed the model."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from lite_model import Message


class Clock:
    """A clock the test moves by hand (`clock.now += timedelta(...)`)."""

    def __init__(self, now: datetime = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def sent(messages: Sequence[Message]) -> dict[str, Any]:
    """The JSON data in a review's user message: {"string": ..., "code": ...}."""
    data: dict[str, Any] = json.loads(messages[1].content.split("\n", 1)[1])
    return data
