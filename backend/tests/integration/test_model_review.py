"""The model review through the API (design §18.3): uncertain prompts in code submitted when a
snapshot's index is built, verdicts applied when the list is built, the store and the budget
across snapshots and restarts, and no call ever caused by a visitor's request on an indexed
snapshot. Real git, the fake scanner, lite-model's FakeModel: no test calls a model."""

import logging
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from lite_model import CallFailed
from lite_model.testing import FakeCall, FakeModel

from lite_prompt.history import CONFIRMED, REVIEW_PENDING
from lite_prompt.review import ROLE, Reviewer, ReviewItem
from tests.api import Api, open_api
from tests.fake_scanner import FakeScanner
from tests.repo_builder import RepoBuilder
from tests.review_helpers import Clock, sent

FILE = "src/Acme/Notes.cs"
REVIEW = "Acme.Notes.Build.reviewPrompt"  # a name alone: 0.5, uncertain
LABEL = "Acme.Notes.Build.summaryPrompt"
STATIC = "Acme.Notes.Build.systemPrompt"
REVIEW_TEXT = "Review the draft for tone and keep the answer short, private ledger"
LABEL_TEXT = "Summary of the meeting notes shown in the sidebar of the app page"
STATIC_TEXT = "You are a careful note taker. Do not invent facts. Return JSON."
REVIEW_ID = f"{FILE}#{REVIEW}"
LABEL_ID = f"{FILE}#{LABEL}"

YES = {"is_prompt": True, "kind": "user", "reason": "Asks a model to review a draft."}
NO = {"is_prompt": False, "kind": "other", "reason": "UI copy for the sidebar."}


def line(symbol: str, text: str, attrs: str = "") -> str:
    return f"    PROMPT {symbol}{f' [{attrs}]' if attrs else ''}: {text}"


def source(*extra: str) -> str:
    return "\n".join(
        [
            "namespace Acme;",
            "// builds the notes requests",
            line(STATIC, STATIC_TEXT, "sink=client.messages.create keyword=system"),
            line(REVIEW, REVIEW_TEXT),
            line(LABEL, LABEL_TEXT),
            *extra,
            "",
        ]
    )


def by_text(call: FakeCall) -> dict[str, Any]:
    """The verdict for the string the call shows: the review prompt is one, the label is not."""
    return YES if sent(call.messages)["string"] == REVIEW_TEXT else NO


def reviewer_for(
    tmp_path: Path, model: FakeModel, max_calls: int = 200, clock: Clock | None = None
) -> Reviewer:
    return Reviewer(
        model,
        "fake:fake-model",
        tmp_path / "cache" / "reviews",
        max_calls_per_day=max_calls,
        clock=clock or Clock(),
    )


def make_repo(root: Path, *extra: str) -> RepoBuilder:
    b = RepoBuilder(root)
    b.write(FILE, source(*extra))
    b.write("prompts/style.md", "Write in plain English.\n")
    b.commit("feat: notes")
    return b


def code_rows(api: Api, at: str) -> dict[str, tuple[str, list[str], float]]:
    listed = api.get("prompts", at=at)["prompts"]
    return {
        p["id"]: (p["detected_by"], p["reasons"], p["confidence"])
        for p in listed
        if p["kind"] == "code"
    }


def listed(api: Api, reviewer: Reviewer) -> dict[str, tuple[str, list[str], float]]:
    """List once (building the index, which submits), wait for the reviews, list again."""
    at = api.sha()
    api.get("prompts", at=at)
    assert reviewer.drain(5)
    return code_rows(api, at)


def test_an_uncertain_prompt_is_pending_then_listed_as_model_reviewed(tmp_path: Path) -> None:
    started, release = threading.Event(), threading.Event()

    def held(call: FakeCall) -> dict[str, Any]:
        started.set()
        assert release.wait(5)
        return by_text(call)

    b = make_repo(tmp_path / "r")
    model = FakeModel(**{ROLE: held})
    reviewer = reviewer_for(tmp_path, model)
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    at = api.sha()
    first = code_rows(api, at)  # builds the index: both uncertain candidates are submitted
    assert started.wait(5)
    assert first[REVIEW_ID] == ("uncertain", ["name: reviewPrompt", REVIEW_PENDING], 0.5)
    assert first[LABEL_ID][0:2] == ("uncertain", ["name: summaryPrompt", REVIEW_PENDING])
    assert first[f"{FILE}#{STATIC}"][0] == "static"  # never reviewed
    release.set()
    assert reviewer.drain(5)
    after = code_rows(api, at)  # the same cached index: the verdicts show without a rebuild
    assert after[REVIEW_ID] == (
        "model",
        ["name: reviewPrompt", "model: user — Asks a model to review a draft."],
        0.5,  # the static score stays
    )
    assert LABEL_ID not in after  # not a prompt: not listed
    assert sorted(sent(c.messages)["string"] for c in model.calls) == sorted(
        [REVIEW_TEXT, LABEL_TEXT]
    )


def test_a_candidate_reviewed_as_not_a_prompt_stays_reachable_by_id(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    reviewer = reviewer_for(tmp_path, FakeModel(**{ROLE: by_text}))
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    assert LABEL_ID not in listed(api, reviewer)
    at = api.sha()
    versions = api.get("versions", at=at, path=LABEL_ID)
    assert len(versions["versions"]) == 1
    content = api.get("content", at=at, path=LABEL_ID, rev=versions["versions"][0]["rev"])
    assert content["text"] == LABEL_TEXT


def test_the_model_is_shown_the_text_and_the_code_around_it(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    model = FakeModel(**{ROLE: by_text})
    reviewer = reviewer_for(tmp_path, model)
    listed(open_api(b.root, scanner=FakeScanner(), reviewer=reviewer), reviewer)
    shown = [sent(call.messages) for call in model.calls]
    code = {data["string"]: data["code"] for data in shown}
    assert code[REVIEW_TEXT].split("\n") == source().split("\n")[:-1]  # the whole short file
    assert "// builds the notes requests" in code[REVIEW_TEXT]


def test_another_snapshot_with_the_same_candidate_makes_no_call(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    model = FakeModel(**{ROLE: by_text})
    reviewer = reviewer_for(tmp_path, model)
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    listed(api, reviewer)
    assert len(model.calls) == 2
    b.write("prompts/style.md", "Write in plain English. Be brief.\n")
    b.commit("docs: style")
    rows = listed(api, reviewer)  # a new snapshot, a new index: the store answers
    assert len(model.calls) == 2
    assert rows[REVIEW_ID][0] == "model"
    assert LABEL_ID not in rows


def test_a_restart_over_the_same_store_makes_no_call(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    first = reviewer_for(tmp_path, FakeModel(**{ROLE: by_text}))
    listed(open_api(b.root, scanner=FakeScanner(), reviewer=first), first)
    model = FakeModel(**{ROLE: AssertionError("must not be called")})
    again = reviewer_for(tmp_path, model)
    rows = listed(open_api(b.root, scanner=FakeScanner(), reviewer=again), again)
    assert model.calls == []
    assert rows[REVIEW_ID][0] == "model"


def test_a_visitor_on_an_indexed_snapshot_never_causes_a_call(tmp_path: Path) -> None:
    """The trigger rule (design §18.3): after the index is built, every read route, however
    often, leaves the reviewer alone — even for candidates that still have no verdict (the first
    review failed, so a submit from a request would call again)."""
    b = make_repo(tmp_path / "r")
    model = FakeModel(**{ROLE: CallFailed("role prompt.review (fake:fake-model) failed: X")})
    reviewer = reviewer_for(tmp_path, model)
    submits: list[list[ReviewItem]] = []
    submit = reviewer.submit

    def counted(items: Any) -> int:
        submits.append(list(items))
        return submit(submits[-1])

    reviewer.submit = counted  # type: ignore[method-assign]
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    rows = listed(api, reviewer)
    assert rows[REVIEW_ID][0:2] == ("uncertain", ["name: reviewPrompt"])  # failed: not pending
    assert (len(submits), len(model.calls)) == (1, 2)
    at = api.sha()
    rev = api.get("versions", at=at, path=REVIEW_ID)["versions"][0]["rev"]
    for _ in range(3):
        api.get("prompts", at=at)
        api.get("versions", at=at, path=REVIEW_ID)
        api.get("content", at=at, path=REVIEW_ID, rev=rev)
        api.get(
            "diff",
            at=at,
            left_path=REVIEW_ID,
            left_rev=rev,
            right_path=LABEL_ID,
            right_rev=rev,
        )
    assert reviewer.drain(5)
    assert (len(submits), len(model.calls)) == (1, 2)


def test_a_failed_review_is_retried_at_the_next_index_build_and_logs_no_text(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    b = make_repo(tmp_path / "r")
    failures = [CallFailed("role prompt.review (fake:fake-model) failed: APIConnectionError")] * 2

    def flaky(call: FakeCall) -> dict[str, Any] | Exception:
        return failures.pop() if failures else by_text(call)

    model = FakeModel(**{ROLE: flaky})
    reviewer = reviewer_for(tmp_path, model)
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    with caplog.at_level(logging.DEBUG):
        rows = listed(api, reviewer)
    assert rows[REVIEW_ID][0:2] == ("uncertain", ["name: reviewPrompt"])
    assert rows[LABEL_ID][0] == "uncertain"
    assert "ledger" not in caplog.text and "sidebar" not in caplog.text
    assert "CallFailed" in caplog.text
    b.write("prompts/style.md", "Write in plain English. Be brief.\n")
    b.commit("docs: style")
    rows = listed(api, reviewer)  # a new snapshot's index submits them again
    assert len(model.calls) == 4
    assert rows[REVIEW_ID][0] == "model"
    assert LABEL_ID not in rows


def test_the_budget_leaves_candidates_uncertain_until_the_next_day(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    clock = Clock()
    model = FakeModel(**{ROLE: by_text})
    reviewer = reviewer_for(tmp_path, model, max_calls=1, clock=clock)
    api = open_api(b.root, scanner=FakeScanner(), reviewer=reviewer)
    rows = listed(api, reviewer)
    assert len(model.calls) == 1
    reviewed_first = sent(model.calls[0].messages)["string"]
    other = LABEL_ID if reviewed_first == REVIEW_TEXT else REVIEW_ID
    assert rows[other][0] == "uncertain"
    assert REVIEW_PENDING not in rows[other][1]
    clock.now += timedelta(days=1)
    rows = listed(api, reviewer)  # the same snapshot: a visitor's list submits nothing
    assert len(model.calls) == 1
    b.write("prompts/style.md", "Write in plain English. Be brief.\n")
    b.commit("docs: style")
    rows = listed(api, reviewer)  # the next day's index build reviews it
    assert len(model.calls) == 2
    assert rows[REVIEW_ID][0] == "model"
    assert LABEL_ID not in rows


def test_confirmed_and_ignored_ids_are_never_submitted(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r", line("Acme.Notes.Build.titlePrompt", REVIEW_TEXT + " (again)"))
    b.write(
        ".lite-prompt.toml",
        f'[code]\nconfirm = ["{REVIEW_ID}"]\nignore = ["{LABEL_ID}"]\n',
    )
    b.commit("config")
    model = FakeModel(**{ROLE: YES})
    reviewer = reviewer_for(tmp_path, model)
    rows = listed(open_api(b.root, scanner=FakeScanner(), reviewer=reviewer), reviewer)
    shown = [sent(c.messages)["string"] for c in model.calls]
    assert shown == [REVIEW_TEXT + " (again)"]
    assert rows[REVIEW_ID][0:2] == ("config", ["name: reviewPrompt", CONFIRMED])
    assert LABEL_ID not in rows
    assert rows[f"{FILE}#Acme.Notes.Build.titlePrompt"][0] == "model"


def test_without_a_reviewer_uncertain_stays_as_before(tmp_path: Path) -> None:
    b = make_repo(tmp_path / "r")
    api = open_api(b.root, scanner=FakeScanner())
    rows = code_rows(api, api.sha())
    assert rows[REVIEW_ID] == ("uncertain", ["name: reviewPrompt"], 0.5)
    assert rows[LABEL_ID][0:2] == ("uncertain", ["name: summaryPrompt"])


def test_in_served_mode_a_request_never_submits_only_the_background_pass_does(
    tmp_path: Path,
) -> None:
    """Codex P7b (High): in served mode a visitor's request must not start a model call, not even
    the first request to a snapshot. Building the index there only prepares the review items; the
    background pass (start-up and each timed refresh, run.review_pass) submits them."""
    from lite_prompt.history import History
    from lite_prompt.server.run import review_pass
    from lite_prompt.sources import Repos
    from lite_prompt.tokens import FakeCounter

    b = make_repo(tmp_path / "r")
    model = FakeModel(**{ROLE: by_text})
    reviewer = reviewer_for(tmp_path, model)
    history = History(
        FakeCounter(), scanner=FakeScanner(), reviewer=reviewer, review_on_build=False
    )
    repos = Repos()
    detail = repos.open_local(b.root)
    snapshot = repos.snapshot(detail.repo_id, detail.sha)
    rows = {p.id: p for p in history.prompts(snapshot).prompts}
    history.versions(snapshot, REVIEW_ID)
    assert reviewer.drain(5)
    assert model.calls == []
    assert (rows[REVIEW_ID].detected_by, rows[REVIEW_ID].reasons) == (
        "uncertain",
        ["name: reviewPrompt"],
    )

    review_pass(repos, history)
    assert reviewer.drain(5)
    assert len(model.calls) == 2
    after = {p.id: p.detected_by for p in history.prompts(snapshot).prompts}
    assert after[REVIEW_ID] == "model" and LABEL_ID not in after
