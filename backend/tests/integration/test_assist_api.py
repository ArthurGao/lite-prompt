"""The assistant's routes (design §20.4-§20.6, §20.9): `POST /api/assist/check` and
`POST /api/repos/{id}/assist`, on the e2e fixture repository. The allow-list runs before any
budget, a code before the allow-list; answers are stored and reused; follow-ups go by
`answer_id` alone. The model is lite-model's FakeModel: no test calls a model or the network."""

import hmac
import json
import logging
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from lite_model.testing import FakeCall, FakeModel

from lite_prompt import assist
from lite_prompt.assist import ROLE
from lite_prompt.assistant import Assistant
from lite_prompt.deploy_config import AssistConfig
from lite_prompt.server.app import create_app
from lite_prompt.server.guard import Served
from lite_prompt.sources import Repos
from tests.api import BASE, TOKEN, client_for
from tests.e2e import fixture_server
from tests.repo_builder import RepoBuilder
from tests.review_helpers import Clock, sent

WRITE = {"origin": BASE, "x-lite-prompt-token": TOKEN}
PUBLIC = "https://prompts.example.org"
PROXY = "p" * 40
SERVED = {
    "host": "prompts.example.org",
    "x-lite-prompt-proxy": PROXY,
    "origin": PUBLIC,
    "x-lite-prompt-token": TOKEN,
}
ADDRESS = "203.0.113.7"
OTHER_ADDRESS = "198.51.100.9"
OWNER = "owner-code-0123456789abcdef"
HIRING = "hiring-code-ABCDEFGHIJ0123"
CODES = {"owner": OWNER, "hm": HIRING}
ANSWER = "prompts/answer.j2"
RESULT = {
    "verdict": "good",
    "summary": "The change narrows the answer to the sources.",
    "issues": [],
    "suggestions": ["Say what to do when the sources are silent."],
    "rewrite": None,
}


def answering(call: FakeCall) -> Any:
    """A structured answer for a button, a text answer for a follow-up."""
    return RESULT if call.schema is not None else "Because the reader is named."


class Fixture:
    """The e2e fixture repository opened in one process, its versions of prompts/answer.j2
    (v1 oldest), and an assistant over a FakeModel whose budgets live under `directory`."""

    def __init__(
        self, tmp_path: Path, *, codes: dict[str, str] | None = None, **limits: int
    ) -> None:
        self.root = fixture_server.build(tmp_path / "fixture")
        self.directory = tmp_path / "cache" / "assist"
        self.codes = codes
        self.limits = limits  # AssistConfig's
        self.address = ADDRESS  # served mode: the X-Forwarded-For entry requests carry
        self.model = FakeModel(**{ROLE: answering})
        self.served = codes is not None
        self.client = self.app(self.assistant())
        detail = self.client.get("/api/repos", headers=self.headers()).json()[0]
        self.repo_id, self.at = detail["repo_id"], detail["sha"]
        rows = self.client.get(
            f"/api/repos/{self.repo_id}/versions",
            params={"at": self.at, "path": ANSWER},
            headers=self.headers(),
        ).json()["versions"]
        self.v3, self.v2, self.v1 = (row["rev"] for row in rows)

    def assistant(self, model: FakeModel | None = None) -> Assistant:
        models = {"backend": "ollama", "model": "m"}
        config = AssistConfig.model_validate({"models": models, **self.limits})
        return Assistant(
            model or self.model,
            "fake:fake-model",
            self.directory,
            config,
            self.codes,
            clock=Clock(),
        )

    def app(self, assistant: Assistant | None) -> TestClient:
        """A new app (a new process, as far as the routes can tell) over a new Repos; the
        assistant's directory, and so its stored answers and budgets, stays."""
        repos = Repos()
        repos.open_local(self.root)
        if not self.served:
            return client_for(repos, assistant=assistant)
        app = create_app(
            repos,
            token=TOKEN,
            static_dir=None,
            origins=set(),
            served=Served(PUBLIC, PROXY),
            assistant=assistant,
        )
        return TestClient(app, base_url=PUBLIC)

    def headers(self) -> dict[str, str]:
        return SERVED | {"x-forwarded-for": self.address} if self.served else WRITE

    def ask(self, client: TestClient | None = None, **body: Any) -> httpx2.Response:
        return (client or self.client).post(
            f"/api/repos/{self.repo_id}/assist",
            json={"at": self.at, **body},
            headers=self.headers(),
        )

    def change(self, left: str, right: str, **body: Any) -> httpx2.Response:
        return self.ask(
            task="review_change",
            left={"path": ANSWER, "rev": left},
            right={"path": ANSWER, "rev": right},
            **body,
        )

    def check(self, body: dict[str, Any]) -> httpx2.Response:
        return self.client.post("/api/assist/check", json=body, headers=self.headers())

    def budget_files(self) -> dict[str, str]:
        if not self.directory.exists():
            return {}
        return {p.name: p.read_text() for p in self.directory.rglob("*") if p.is_file()}


def error_code(r: httpx2.Response) -> tuple[int, str]:
    code: str = r.json()["error"]["code"]
    return r.status_code, code


# /api/info


def test_info_without_an_assistant(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    info = fx.app(assistant=None).get("/api/info").json()
    assert info["assist"] is None


def test_info_with_an_assistant_local_and_served(tmp_path: Path) -> None:
    local = Fixture(tmp_path / "local")
    assert local.client.get("/api/info").json()["assist"] == {
        "needs_code": False,
        "limits": {"calls_per_code_per_day": 30, "calls_per_day": 100},
    }
    served = Fixture(tmp_path / "served", codes=CODES)
    info = served.client.get("/api/info", headers=SERVED).json()
    assert info["assist"] == {
        "needs_code": True,
        "limits": {"calls_per_code_per_day": 30, "calls_per_day": 100},
    }


def test_routes_without_an_assistant_are_404(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    client = fx.app(assistant=None)
    r = client.post("/api/assist/check", json={"code": None}, headers=WRITE)
    assert error_code(r) == (404, "assist_disabled")
    r = fx.ask(client, task="improve", target={"path": ANSWER, "rev": fx.v3})
    assert error_code(r) == (404, "assist_disabled")


# /api/assist/check


def test_check_local_needs_no_code(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    assert fx.check({}).json() == {"name": "local", "remaining_today": 100}
    assert fx.check({"code": "anything"}).json() == {"name": "local", "remaining_today": 100}


def test_check_served(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    assert error_code(fx.check({})) == (403, "assist_code_invalid")
    assert error_code(fx.check({"code": OWNER + "x"})) == (403, "assist_code_invalid")
    r = fx.check({"code": f"  {HIRING} "})
    assert r.json() == {"name": "hm", "remaining_today": 30}
    assert error_code(fx.check({"code": "x" * 201})) == (400, "bad_request")  # at most 200
    assert fx.model.calls == []


def test_wrong_codes_lock_out_their_own_address_only(tmp_path: Path) -> None:
    """Served mode counts wrong codes per client address (the last X-Forwarded-For entry):
    one visitor's typos never lock the others out (design §20.3)."""
    fx = Fixture(tmp_path, codes=CODES, bad_codes_per_ip_per_hour=2)
    assert error_code(fx.check({"code": OWNER + "x"})) == (403, "assist_code_invalid")
    assert error_code(fx.change(fx.v1, fx.v3, code=HIRING + "x")) == (403, "assist_code_invalid")
    locked = fx.change(fx.v1, fx.v3, code=HIRING)  # a right code, from the locked address
    assert error_code(locked) == (429, "assist_quota")
    assert "wrong codes" in locked.json()["error"]["message"]
    fx.address = OTHER_ADDRESS
    r = fx.change(fx.v1, fx.v3, code=HIRING)
    assert r.status_code == 200, r.text
    assert len(fx.model.calls) == 1


def test_calls_per_address_a_minute(tmp_path: Path) -> None:
    """Served mode's per-minute limit counts each client address apart (design §20.3)."""
    fx = Fixture(tmp_path, codes=CODES, calls_per_ip_per_minute=1)
    assert fx.change(fx.v1, fx.v3, code=OWNER).status_code == 200
    again = fx.change(fx.v2, fx.v3, code=OWNER)  # not stored: a second call
    assert error_code(again) == (429, "assist_quota")
    assert "at most 1 a minute" in again.json()["error"]["message"]
    fx.address = OTHER_ADDRESS
    r = fx.change(fx.v2, fx.v3, code=OWNER)
    assert r.status_code == 200, r.text
    assert len(fx.model.calls) == 2


# /api/repos/{id}/assist: who and what


@pytest.mark.parametrize("code", [None, "", OWNER[:-1]])
def test_served_without_a_valid_code_is_403_and_no_model_call(
    tmp_path: Path, code: str | None
) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    r = fx.change(fx.v1, fx.v3, code=code)
    assert error_code(r) == (403, "assist_code_invalid")
    assert fx.model.calls == []
    assert fx.budget_files() == {}


def test_a_code_is_checked_before_the_allow_list(tmp_path: Path) -> None:
    """Design §20.6: a request without a code learns nothing of the repository."""
    fx = Fixture(tmp_path, codes=CODES)
    r = fx.ask(task="improve", at="0" * 40, target={"path": "nope.txt", "rev": fx.v3})
    assert error_code(r) == (403, "assist_code_invalid")


@pytest.mark.parametrize(
    "body",
    [
        {"at": "0" * 40},  # a snapshot this process never resolved
        {"right": {"path": "prompts/missing.j2", "rev": "x"}},  # not a prompt
        {"right": {"path": ANSWER, "rev": "f" * 40}},  # not one of its versions
        {"left": {"path": ANSWER, "rev": "HEAD"}},  # a ref name
    ],
)
def test_allow_list_404_before_any_budget(tmp_path: Path, body: dict[str, Any]) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    request = {
        "task": "review_change",
        "code": OWNER,
        "left": {"path": ANSWER, "rev": fx.v1},
        "right": {"path": ANSWER, "rev": fx.v3},
    } | body
    r = fx.ask(**request)
    assert error_code(r) == (404, "not_found")
    assert fx.model.calls == []
    assert fx.budget_files() == {}  # no budget taken, nothing stored
    assert fx.check({"code": OWNER}).json() == {"name": "owner", "remaining_today": 30}


def test_review_change_shows_subjects_diff_and_variables(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    r = fx.change(fx.v1, fx.v3)
    assert r.status_code == 200, r.text
    answer = r.json()
    assert answer["task"] == "review_change"
    assert answer["cached"] is False
    assert answer["truncated"] == []
    assert answer["model"] == {"id": "fake-model", "backend": "fake"}
    assert answer["remaining_today"] == 99
    assert answer["result"] == RESULT
    assert answer["text"] is None
    [call] = fx.model.calls
    data = sent(call.messages)
    assert data["subjects"] == ["fix: say only", "feat: address the reader"]
    assert data["variables"]["variables"] == {"added": ["title"], "removed": []}
    assert data["left"] == "You answer from the sources below.\n"
    assert data["right"] == "You answer only from the sources below, {{ title }}.\n语气：简洁。\n"
    assert "-You answer from the sources below." in data["diff"]
    assert "+You answer only from the sources below, {{ title }}." in data["diff"]
    assert data["tokens"] == {"left": 6, "right": 11}  # words (FakeCounter)
    assert "code" not in data
    # the id names the task, both blobs, the subjects and the (absent) code context
    blobs = {
        row["rev"]: row["blob"]
        for row in fx.client.get(
            f"/api/repos/{fx.repo_id}/versions", params={"at": fx.at, "path": ANSWER}
        ).json()["versions"]
    }
    subjects = json.dumps(["fix: say only", "feat: address the reader"])
    parts = [blobs[fx.v1], blobs[fx.v3], subjects, ""]
    assert answer["answer_id"] == assist.answer_id("review_change", parts, "fake:fake-model")


def test_subjects_only_when_left_is_older_on_the_same_prompt(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    assert fx.change(fx.v2, fx.v3).status_code == 200
    assert fx.change(fx.v3, fx.v1).status_code == 200  # newer on the left
    assert fx.change(fx.v2, fx.v2).status_code == 200  # the same version
    route_rev = fx.client.get(
        f"/api/repos/{fx.repo_id}/versions", params={"at": fx.at, "path": "prompts/route.txt"}
    ).json()["versions"][0]["rev"]
    route = fx.ask(  # two prompts
        task="review_change",
        left={"path": "prompts/route.txt", "rev": route_rev},
        right={"path": ANSWER, "rev": fx.v3},
    )
    assert route.status_code == 200, route.text
    shown = [sent(call.messages) for call in fx.model.calls]
    assert [d["subjects"] for d in shown] == [["feat: address the reader"], [], [], []]
    assert ["subjects_note" in d for d in shown] == [False, True, True, True]


def test_a_stored_answer_is_returned_without_a_call(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    first = fx.change(fx.v1, fx.v3, code=OWNER).json()
    again = fx.change(fx.v1, fx.v3, code=HIRING).json()
    assert len(fx.model.calls) == 1
    assert again["cached"] is True
    assert again["answer_id"] == first["answer_id"]
    assert again["result"] == first["result"]
    assert again["remaining_today"] == 30  # the hiring manager's code spent nothing
    assert first["remaining_today"] == 29


def test_improve_shows_the_text_and_its_variables(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    r = fx.ask(task="improve", target={"path": ANSWER, "rev": fx.v3})
    assert r.status_code == 200, r.text
    assert r.json()["task"] == "improve"
    data = sent(fx.model.calls[0].messages)
    assert data["text"] == "You answer only from the sources below, {{ title }}.\n语气：简洁。\n"
    assert data["variables"]["variables"] == ["title"]
    assert data["tokens"] == 11


def test_improve_a_prompt_in_code_shows_the_code_around_it(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    prompts = fx.client.get(f"/api/repos/{fx.repo_id}/prompts", params={"at": fx.at}).json()
    [code_id] = [p["id"] for p in prompts["prompts"] if p["kind"] == "code"]
    versions = fx.client.get(
        f"/api/repos/{fx.repo_id}/versions", params={"at": fx.at, "path": code_id}
    ).json()["versions"]
    r = fx.ask(task="improve", target={"path": code_id, "rev": versions[0]["rev"]})
    assert r.status_code == 200, r.text
    data = sent(fx.model.calls[0].messages)
    rule = "Answer only from the sources."
    assert data["text"] == f"You are a drafting assistant. {rule} Never invent."
    assert "public class DraftService" in data["code"]
    assert "private const string SystemPrompt" in data["code"]


def test_the_working_copy_is_named_by_its_text(tmp_path: Path) -> None:
    """Design §20.9: a WORKTREE side has no blob, so the answer's id hashes its text; an edit
    asks again, and no subjects are sent."""
    fx = Fixture(tmp_path)
    worktree = fx.root / ANSWER
    worktree.write_text("Answer briefly.\n")
    first = fx.change(fx.v3, "WORKTREE").json()
    assert fx.change(fx.v3, "WORKTREE").json()["cached"] is True
    worktree.write_text("Answer at length.\n")
    second = fx.change(fx.v3, "WORKTREE").json()
    assert second["cached"] is False
    assert second["answer_id"] != first["answer_id"]
    assert len(fx.model.calls) == 2
    assert [sent(c.messages)["subjects"] for c in fx.model.calls] == [[], []]
    assert sent(fx.model.calls[1].messages)["right"] == "Answer at length.\n"


# follow-ups


def test_follow_up_by_answer_id_after_a_restart(tmp_path: Path) -> None:
    """Design §20.9: the stored record holds the data block, so a follow-up in a new process,
    with its `at` long gone, needs nothing from git."""
    fx = Fixture(tmp_path)
    first = fx.change(fx.v1, fx.v3).json()
    model = FakeModel(**{ROLE: answering})
    restarted = fx.app(assistant=fx.assistant(model))
    r = fx.ask(
        restarted,
        task="review_change",
        at="0" * 40,
        follow_up={"answer_id": first["answer_id"], "question": "Why is it good?"},
    )
    assert r.status_code == 200, r.text
    answer = r.json()
    assert answer["answer_id"] == first["answer_id"]
    assert answer["text"] == "Because the reader is named."
    assert answer["result"] is None
    assert answer["cached"] is False
    assert answer["remaining_today"] == 98  # the follow-up is a call too
    [call] = model.calls
    assert call.schema is None
    assert sent(call.messages)["subjects"] == ["fix: say only", "feat: address the reader"]
    assert call.messages[-1].content == "Why is it good?"


@pytest.mark.parametrize("answer_id", ["a" * 64, "../budget", ""])
def test_follow_up_to_an_unknown_answer_is_404(tmp_path: Path, answer_id: str) -> None:
    fx = Fixture(tmp_path)
    r = fx.ask(task="improve", follow_up={"answer_id": answer_id, "question": "Why?"})
    assert error_code(r) == (404, "answer_not_found")
    assert fx.model.calls == []


def test_follow_up_needs_a_code_in_served_mode(tmp_path: Path) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    first = fx.change(fx.v1, fx.v3, code=OWNER).json()
    r = fx.ask(task="review_change", follow_up={"answer_id": first["answer_id"], "question": "?"})
    assert error_code(r) == (403, "assist_code_invalid")
    # an unknown answer too: without a code the route says nothing of which answers exist
    unknown = fx.ask(task="review_change", follow_up={"answer_id": "a" * 64, "question": "?"})
    assert error_code(unknown) == (403, "assist_code_invalid")
    assert len(fx.model.calls) == 1


# bad requests


@pytest.mark.parametrize(
    "body",
    [
        # P9b: a draft side anywhere is refused (P9c lifts it)
        {"task": "improve", "target": {"path": ANSWER, "text": "Draft.\n"}},
        {
            "task": "review_change",
            "left": {"path": ANSWER, "rev": "V1"},
            "right": {"path": ANSWER, "text": "Draft.\n"},
        },
        # the fields a task takes
        {"task": "review_change", "left": {"path": ANSWER, "rev": "V1"}},
        {"task": "improve"},
        {
            "task": "improve",
            "target": {"path": ANSWER, "rev": "V1"},
            "left": {"path": ANSWER, "rev": "V1"},
        },
        {"task": "translate", "target": {"path": ANSWER, "rev": "V1"}},
        # a follow-up names one first answer, and asks something short
        {"task": "improve", "follow_up": {"question": "Why?"}},
        {
            "task": "improve",
            "target": {"path": ANSWER, "rev": "V1"},
            "follow_up": {"first_answer": RESULT, "question": "Why?"},
        },
        {
            "task": "improve",
            "follow_up": {"answer_id": "a" * 64, "first_answer": RESULT, "question": "Why?"},
        },
        {"task": "improve", "follow_up": {"answer_id": "a" * 64, "question": "x" * 1001}},
        {"task": "improve", "code": "x" * 201, "target": {"path": ANSWER, "rev": "V1"}},
        {"task": "improve", "follow_up": {"answer_id": "a" * 64, "question": ""}},
    ],
)
def test_bad_requests_are_400_before_anything(tmp_path: Path, body: dict[str, Any]) -> None:
    fx = Fixture(tmp_path)
    shown = json.loads(json.dumps(body).replace('"V1"', json.dumps(fx.v1)))
    r = fx.ask(**shown)
    assert error_code(r) == (400, "bad_request"), r.text
    assert fx.model.calls == []
    assert fx.budget_files() == {}


def test_the_assist_route_takes_a_large_body_and_check_keeps_4k(tmp_path: Path) -> None:
    """Design §20.9: 512 KB on /assist (a draft side, P9c), 4 KB on every other POST."""
    fx = Fixture(tmp_path)
    big = fx.ask(task="improve", target={"path": ANSWER, "text": "x" * 50_000})
    assert error_code(big) == (400, "bad_request")  # past the guard: the P9b refusal
    r = fx.check({"code": "x" * 5000})
    assert error_code(r) == (413, "too_large")
    lookalike = fx.client.post(
        f"/api/repos/{fx.repo_id}/assist/x", json={"code": "x" * 5000}, headers=WRITE
    )
    assert error_code(lookalike) == (413, "too_large")


# codes never leave the environment


def test_no_code_in_any_response_or_log(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    fx = Fixture(tmp_path, codes=CODES)
    responses: list[httpx2.Response] = []
    with caplog.at_level(logging.DEBUG):
        responses.append(fx.check({"code": OWNER}))
        responses.append(fx.check({"code": OWNER + "-wrong"}))
        first = fx.change(fx.v1, fx.v3, code=OWNER)
        responses.append(first)
        responses.append(fx.change(fx.v1, fx.v3, code=HIRING))  # stored
        follow = {"answer_id": first.json()["answer_id"], "question": f"is {OWNER} fine?"}
        responses.append(fx.ask(task="review_change", code=HIRING, follow_up=follow))
        responses.append(fx.change(fx.v1, "f" * 40, code=OWNER))  # 404
        responses.append(fx.ask(task="improve", code=HIRING))  # 400
        responses.append(fx.change(fx.v1, fx.v3, code=HIRING[:-1]))  # 403
    assert [r.status_code for r in responses] == [200, 403, 200, 200, 200, 404, 400, 403]
    assert caplog.records  # the paths above log names, never codes
    for code in CODES.values():
        assert code not in caplog.text
        for r in responses:
            assert code[:12] not in r.text
    assert "hm" in caplog.text


# the e2e fixture server's assistant (frontend/e2e)


def test_the_fixture_servers_assistant(tmp_path: Path) -> None:
    fx = Fixture(tmp_path)
    client = fx.app(assistant=fixture_server.fake_assistant(tmp_path / "e2e-assist"))
    first = fx.ask(
        client,
        task="review_change",
        left={"path": ANSWER, "rev": fx.v1},
        right={"path": ANSWER, "rev": fx.v3},
    )
    assert first.status_code == 200, first.text
    result = first.json()["result"]
    assert result["verdict"] == "mixed"
    assert [issue["quote"] for issue in result["issues"]] == ["only"]
    assert result["rewrite"]
    follow = {"answer_id": first.json()["answer_id"], "question": "why?"}
    r = fx.ask(client, task="review_change", follow_up=follow)
    assert r.json()["text"] == "Follow-up answer."
    assert client.get("/api/info").json()["assist"]["needs_code"] is False


def test_subjects_follow_a_renamed_prompt(tmp_path: Path) -> None:
    """A side named by the prompt's id at its version (here its path before a rename) is the
    same prompt: its history is found by that id, and the subjects run across the rename."""
    builder = RepoBuilder(tmp_path / "renamed")
    builder.write("prompts/old.txt", "Summarise the text.\n")
    builder.commit("feat: first")
    builder.write("prompts/old.txt", "Summarise the text briefly.\n")
    builder.commit("fix: second")
    builder.rename("prompts/old.txt", "prompts/new.txt")
    builder.commit("refactor: move the prompt")
    builder.write("prompts/new.txt", "Summarise the text briefly, for {{ reader }}.\n")
    builder.commit("feat: last")
    repos = Repos()
    detail = repos.open_local(builder.root)
    model = FakeModel(**{ROLE: answering})
    config = AssistConfig.model_validate({"models": {"backend": "ollama", "model": "m"}})
    helper = Assistant(model, "fake:fake-model", tmp_path / "assist", config, None, clock=Clock())
    client = client_for(repos, assistant=helper)
    base = f"/api/repos/{detail.repo_id}"
    rows = client.get(
        f"{base}/versions", params={"at": detail.sha, "path": "prompts/new.txt"}
    ).json()["versions"]
    assert [row["path"] for row in rows] == [
        "prompts/new.txt",
        "prompts/old.txt",
        "prompts/old.txt",
    ]
    r = client.post(
        f"{base}/assist",
        json={
            "at": detail.sha,
            "task": "review_change",
            "left": {"path": "prompts/old.txt", "rev": rows[2]["rev"]},
            "right": {"path": "prompts/new.txt", "rev": rows[0]["rev"]},
        },
        headers=WRITE,
    )
    assert r.status_code == 200, r.text
    assert sent(model.calls[0].messages)["subjects"] == ["fix: second", "feat: last"]


def test_a_code_is_checked_once_per_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One check per ask (`Assistant.admit`), before the allow-list: each configured code is
    compared once, a follow-up's too."""
    compared: list[bytes] = []
    real = hmac.compare_digest

    def counting(a: bytes, b: bytes) -> bool:
        compared.append(b)
        return real(a, b)

    fx = Fixture(tmp_path, codes=CODES)
    monkeypatch.setattr(hmac, "compare_digest", counting)
    first = fx.change(fx.v1, fx.v3, code=OWNER).json()
    assert len(compared) == len(CODES)
    fx.ask(
        task="review_change",
        code=OWNER,
        follow_up={"answer_id": first["answer_id"], "question": "?"},
    )
    assert len(compared) == 2 * len(CODES)
    assert error_code(fx.change(fx.v1, fx.v3, code="wrong-code-0123456789ab")) == (
        403,
        "assist_code_invalid",
    )
    assert len(compared) == 3 * len(CODES)


def test_a_follow_up_names_its_answers_task(tmp_path: Path) -> None:
    """A follow-up by `answer_id` goes on with the stored answer's own task only: another task
    is a bad request, refused after the code and before any budget or model call."""
    fx = Fixture(tmp_path, codes=CODES)
    first = fx.change(fx.v1, fx.v3, code=OWNER).json()
    before = fx.budget_files()
    r = fx.ask(
        task="improve",
        code=OWNER,
        follow_up={"answer_id": first["answer_id"], "question": "Why?"},
    )
    assert error_code(r) == (400, "bad_request")
    assert r.json()["error"]["message"] == "this answer belongs to another task"
    assert len(fx.model.calls) == 1  # the first answer's call only
    assert fx.budget_files() == before
    # without a valid code, the code is refused first: nothing is said of the answer
    wrong = fx.ask(task="improve", follow_up={"answer_id": first["answer_id"], "question": "?"})
    assert error_code(wrong) == (403, "assist_code_invalid")
