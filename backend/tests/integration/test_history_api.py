"""P1 acceptance (design §15) through the API: prompts, versions, content, snapshots, allow-list."""

from pathlib import Path

import pytest

from lite_prompt.sources import Repos
from tests.api import Api, open_api
from tests.fakes import recording_git
from tests.repo_builder import RepoBuilder
from tests.scenarios import BODY, Scenario, build_scenario


@pytest.fixture
def scenario(tmp_path: Path) -> Scenario:
    return build_scenario(tmp_path / "repo")


def test_prompt_list(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    at = api.sha()
    listed = api.get("prompts", at=at)
    assert listed["at"] == at
    assert listed["config_source"] == "default"
    assert listed["config_error"] is None
    assert [(p["path"], p["versions"], p["modified"]) for p in listed["prompts"]] == [
        ("prompts/answer.j2", 7, False),
        ("prompts/gone.md", 1, False),
        ("prompts/moved.md", 1, False),
    ]
    answer = listed["prompts"][0]
    assert (
        answer["last_change"]
        == scenario.builder.git("show", "-s", "--format=%aI", scenario.shas["evil"]).strip()
    )
    assert answer["latest_mark"] is None


def test_versions_follow_the_main_line(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    listed = api.get("versions", at=api.sha(), path="prompts/answer.j2")
    assert listed["path"] == "prompts/answer.j2"
    assert listed["history_start"] == "root"
    s = scenario.shas
    got = [(v["rev"], v["number"], v["path"], v["is_merge"], v["kind"]) for v in listed["versions"]]
    assert got == [
        (s["evil"], 7, "prompts/answer.j2", True, "commit"),  # evil merge: a version
        # `merge -s ours` and the mode-only commit are not versions
        (s["merge"], 6, "prompts/answer.j2", True, "commit"),  # a merged branch counts once
        (s["rename"], 5, "prompts/answer.j2", False, "commit"),  # rename with an edit
        (s["edit3"], 4, "prompts/qa.j2", False, "commit"),
        (s["edit2"], 3, "prompts/qa.j2", False, "commit"),
        (s["edit1"], 2, "prompts/qa.j2", False, "commit"),
        (s["create"], 1, "prompts/qa.j2", False, "commit"),
    ]
    first = listed["versions"][-1]
    assert first["subject"] == "feat: qa prompt"
    assert first["author"] == "Prompt Tester"
    assert first["date"] == "2026-01-01T00:00:00Z"
    assert (
        first["blob"] == scenario.builder.git("rev-parse", f"{s['create']}:prompts/qa.j2").strip()
    )
    assert first["marks"] == []
    assert first["tokens"] is None  # the list reads no blobs (design §7); content carries it


def test_delete_and_readd_starts_history_at_the_readd(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    listed = api.get("versions", at=api.sha(), path="prompts/gone.md")
    assert listed["history_start"] == "added"
    assert [v["rev"] for v in listed["versions"]] == [scenario.shas["gone_readd"]]


def test_pure_rename_is_not_a_version(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    listed = api.get("versions", at=api.sha(), path="prompts/moved.md")
    assert listed["history_start"] == "root"
    assert [(v["rev"], v["path"]) for v in listed["versions"]] == [
        (scenario.shas["create"], "prompts/stay.md")
    ]


def test_content_of_an_old_version_at_its_old_path(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    at, create = api.sha(), scenario.shas["create"]
    got = api.get("content", at=at, path="prompts/qa.j2", rev=create)
    assert got["text"] == "Hello {{ name }}\n" + BODY
    assert got["rev"] == create
    assert got["path"] == "prompts/qa.j2"
    assert got["blob"] == scenario.builder.git("rev-parse", f"{create}:prompts/qa.j2").strip()
    text = "Hello {{ name }}\n" + BODY
    assert got["tokens"] == {
        "estimate": len(text.split()),
        "encoding": "o200k_base",
        "reason": None,
    }
    assert got["variables"]["variables"] == ["name"]
    newest = api.get("content", at=at, path="prompts/answer.j2", rev=scenario.shas["evil"])
    assert newest["text"] == scenario.builder.read("prompts/answer.j2")


def test_content_by_the_current_path_of_a_renamed_prompt(scenario: Scenario) -> None:
    """Allow-list (design §13.4): a path in the prompt set and a rev in that prompt's version list.
    The current path with a version from before the rename reads it at its path then."""
    api = open_api(scenario.root)
    at, create = api.sha(), scenario.shas["create"]
    got = api.get("content", at=at, path="prompts/answer.j2", rev=create)
    assert got["text"] == "Hello {{ name }}\n" + BODY
    assert got["path"] == "prompts/qa.j2"  # where the text lives at that version
    assert got["rev"] == create
    # gone.md existed at `create`, but its history starts at the re-add: not one of its versions
    assert api.status("content", at=at, path="prompts/gone.md", rev=create) == (404, "not_found")


def test_unreadable_versions_are_422(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/big.txt", "x" * (1024 * 1024) + "y")  # one byte over 1 MB
    b.write("prompts/edge.txt", "x" * (1024 * 1024))  # exactly 1 MB: readable
    (b.root / "prompts").mkdir(exist_ok=True)
    (b.root / "prompts/bin.md").write_bytes(b"text then \x00 a NUL")
    (b.root / "prompts/late.md").write_bytes(b"a" * 9000 + b"\x00")  # NUL after the first 8 KB
    sha = b.commit("files")
    api = open_api(b.root)
    listed = api.get("prompts", at=sha)  # listing reads no blob, so all four are listed
    assert [p["path"] for p in listed["prompts"]] == [
        "prompts/big.txt",
        "prompts/bin.md",
        "prompts/edge.txt",
        "prompts/late.md",
    ]
    assert api.status("content", at=sha, path="prompts/big.txt", rev=sha) == (422, "too_large")
    assert api.status("content", at=sha, path="prompts/bin.md", rev=sha) == (422, "not_text")
    assert len(api.get("content", at=sha, path="prompts/edge.txt", rev=sha)["text"]) == 1024 * 1024
    assert api.get("content", at=sha, path="prompts/late.md", rev=sha)["text"].endswith("\x00")


def test_snapshot_survives_a_new_commit(scenario: Scenario) -> None:
    api = open_api(scenario.root)
    old = api.sha()
    scenario.builder.write("prompts/answer.j2", "Rewritten.\n")
    newest = scenario.builder.commit("rewrite")
    assert api.status("prompts", at=newest) == (404, "not_found")  # not resolved yet
    new = api.sha()
    assert new == newest
    old_versions = api.get("versions", at=old, path="prompts/answer.j2")["versions"]
    new_versions = api.get("versions", at=new, path="prompts/answer.j2")["versions"]
    assert len(old_versions) == 7
    assert [v["rev"] for v in new_versions] == [newest] + [v["rev"] for v in old_versions]
    # the old snapshot does not know the new version
    assert api.status("content", at=old, path="prompts/answer.j2", rev=newest) == (
        404,
        "not_found",
    )


def test_allow_list_refuses_before_any_git_call(tmp_path: Path, scenario: Scenario) -> None:
    exe, log = recording_git(tmp_path)
    api = open_api(scenario.root, exe)
    at = api.sha()
    api.get("versions", at=at, path="prompts/answer.j2")  # warms the snapshot's index
    calls = log.read_text()
    evil, create = scenario.shas["evil"], scenario.shas["create"]
    refused = [
        ("prompts", {"at": create}),  # a real commit, never resolved by this process
        ("prompts", {"at": "HEAD"}),
        ("versions", {"at": at, "path": "README.md"}),  # tracked, but not a prompt
        ("versions", {"at": at, "path": "prompts/__init__.py"}),
        ("versions", {"at": at, "path": "--output=/tmp/x"}),
        ("versions", {"at": at, "path": "../outside.md"}),
        ("versions", {"at": "main", "path": "prompts/answer.j2"}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": "main"}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": "HEAD"}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": evil[:12]}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": "--output=/tmp/x"}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": scenario.shas["mode"]}),
        ("content", {"at": at, "path": "README.md", "rev": evil}),
        ("content", {"at": at, "path": "--", "rev": evil}),
        ("content", {"at": at, "path": "prompts/answer.j2", "rev": "WORKTREE"}),  # unmodified
    ]
    for endpoint, params in refused[:-1]:
        assert api.status(endpoint, **params) == (404, "not_found"), (endpoint, params)
    # No request input reached git (design §13.4): the only calls since the warm-up are the
    # index cache's tag fingerprint, a fixed command (refused `at` values do not even get that).
    fingerprint = (
        "--no-pager -c core.quotepath=off -c core.fsmonitor=false "
        "for-each-ref --format=%(refname)%00%(objectname) refs/tags/"
    )
    new_calls = log.read_text()[len(calls) :].splitlines()
    bad_at = sum(1 for _, params in refused[:-1] if params["at"] != at)  # refused before git
    assert new_calls == [fingerprint] * (len(refused) - 1 - bad_at)
    endpoint, params = refused[-1]
    assert api.status(endpoint, **params) == (404, "not_found")


def test_repo_config_is_read_at_the_snapshot(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("agents/system.txt", "system\n")
    b.write("prompts/a.md", "a\n")
    b.write(".lite-prompt.toml", 'include = ["agents/**"]\n')
    sha = b.commit("config")
    b.write(".lite-prompt.toml", 'include = ["prompts/**"]\n')  # uncommitted: ignored
    api = open_api(b.root)
    listed = api.get("prompts", at=sha)
    assert listed["config_source"] == "repo"
    assert listed["config_error"] is None
    assert [p["path"] for p in listed["prompts"]] == ["agents/system.txt"]


def test_invalid_repo_config_falls_back_to_defaults(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.md", "a\n")
    b.write(".lite-prompt.toml", 'include = "agents/**"\n')
    sha = b.commit("bad config")
    listed = open_api(b.root).get("prompts", at=sha)
    assert listed["config_source"] == "default"
    assert listed["config_error"] is not None
    assert listed["config_error"].startswith(".lite-prompt.toml: ")
    assert "include" in listed["config_error"]
    assert [p["path"] for p in listed["prompts"]] == ["prompts/a.md"]


def test_command_line_rules_reach_the_prompt_list(tmp_path: Path) -> None:
    """`liteprompt view --include …` → Repos(rule_overrides=…) → discovery (design §7)."""
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.txt", "a\n")
    b.write("other/b.txt", "b\n")
    b.commit("first")
    repos = Repos(rule_overrides={"include": ["other/**"]})
    api = Api(repos, repos.open_local(b.root).repo_id)
    listed = api.get("prompts", at=api.sha())
    assert [p["path"] for p in listed["prompts"]] == ["other/b.txt"]
    assert listed["config_source"] == "cli"


def test_diff_two_versions(tmp_path: Path) -> None:
    """P3 wiring (design §9-§11): the diff of two versions with spans, variables and tokens."""
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.j2", "Hello {{ name }}\nBe brief.\n")
    old = b.commit("first")
    b.write("prompts/a.j2", "Hello {{ name }}\nBe very brief, {{ title }}.\n")
    new = b.commit("second")
    api = open_api(b.root)
    got = api.get(
        "diff",
        at=api.sha(),
        left_path="prompts/a.j2",
        left_rev=old,
        right_path="prompts/a.j2",
        right_rev=new,
    )
    assert (got["left"], got["right"]) == (
        {"path": "prompts/a.j2", "rev": old},
        {"path": "prompts/a.j2", "rev": new},
    )
    kinds = [(line["kind"], line["text"]) for hunk in got["hunks"] for line in hunk["lines"]]
    assert kinds == [
        ("equal", "Hello {{ name }}"),
        ("delete", "Be brief."),
        ("insert", "Be very brief, {{ title }}."),
    ]
    inserted = got["hunks"][0]["lines"][2]
    assert any(s["kind"] == "insert" for s in inserted["spans"])
    assert got["variables"]["variables"]["added"] == ["title"]
    assert got["variables"]["variables"]["unchanged"] == ["name"]
    assert (got["tokens"]["left"]["estimate"], got["tokens"]["right"]["estimate"]) == (6, 10)


def test_diff_refuses_like_content(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("prompts/a.txt", "a\n")
    sha = b.commit("first")
    api = open_api(b.root)
    base = {"at": api.sha(), "left_path": "prompts/a.txt", "right_path": "prompts/a.txt"}
    assert api.status("diff", **base, left_rev=sha, right_rev="f" * 40) == (404, "not_found")
    assert api.status("diff", **base, left_rev=sha, right_rev=sha, context="-2") == (
        400,
        "bad_request",
    )


def test_file_prompts_carry_their_identity(scenario: Scenario) -> None:
    """Contracts for P7 (design §18.5): a prompt file's id is its path, kind "file", and the
    code-only fields stay empty; the versions list names the id it answers for."""
    api = open_api(scenario.root)
    at = api.sha()
    answer = api.get("prompts", at=at)["prompts"][0]
    assert (answer["id"], answer["kind"]) == ("prompts/answer.j2", "file")
    assert (answer["language"], answer["symbol"], answer["line"]) == (None, None, None)
    assert (answer["confidence"], answer["detected_by"], answer["reasons"]) == (None, None, [])
    assert api.get("versions", at=at, path="prompts/answer.j2")["id"] == "prompts/answer.j2"
    content = api.get("content", at=at, path="prompts/answer.j2", rev=scenario.shas["evil"])
    assert content["code_context"] is None
