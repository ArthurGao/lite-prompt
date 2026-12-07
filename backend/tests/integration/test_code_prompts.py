"""Prompts in code through the API (design §18.4, §18.5, §13): ids, verdicts, history across text
changes, moves within the file, a file rename and a repeated symbol, content with the code around
it, diffs, marks, the working copy, the allow-list and the read-only guarantee. Real git; the
scanner is a fake (tests/fake_scanner.py), as tree-sitter is not what these tests are about."""

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest

from lite_prompt.history import CONFIRMED, CONTEXT_LINES
from lite_prompt.sources import Repos
from tests.api import Api, open_api
from tests.fake_scanner import FakeScanner
from tests.fakes import recording_git
from tests.integration.test_read_only import tree_state
from tests.remotes import bare_remote, clone_dir, objects, settings_for
from tests.repo_builder import RepoBuilder

OLD = "src/Acme/DraftService.cs"
NEW = "src/Acme/Drafting/DraftService.cs"
SYSTEM = "Acme.DraftService.Build.systemPrompt"
USER = "Acme.DraftService.Build.userPrompt"
REVIEW = "Acme.DraftService.Review.reviewPrompt"

SYSTEM_1 = "You are a drafting assistant. Do not invent facts."
SYSTEM_2 = "You are a drafting assistant for project managers. Do not invent facts."
SYSTEM_3 = SYSTEM_2 + " Return JSON."
USER_1 = "Question: {question}\\nAnswer in one paragraph only."
USER_2 = "Context: {context}\\nUse only the context above, nothing else."
REVIEW_1 = "Review the draft for tone and keep it short please"
LOG = "Failed to process the document for the tenant, retrying"


def line(symbol: str, text: str, attrs: str = "") -> str:
    return f"    PROMPT {symbol}{f' [{attrs}]' if attrs else ''}: {text}"


def system(text: str) -> str:
    return line(SYSTEM, text, "sink=client.messages.create keyword=system")


def source(*body: str) -> str:
    return "\n".join(["namespace Acme;", "public class DraftService", "{", *body, "}", ""])


LOG_LINE = line("Acme.DraftService.Log.message", LOG, "sink=_logger.LogError")


@dataclass
class Repo:
    builder: RepoBuilder
    shas: dict[str, str] = field(default_factory=dict)

    def blob(self, sha: str, path: str) -> str:
        return self.builder.git("rev-parse", f"{sha}:{path}").strip()


def build_repo(root: Path) -> Repo:
    """c1 create → c2 system text edited → c3 system moved down (same text) → c4 a second
    userPrompt (the first becomes @1) → c5 file renamed → c6 system text edited again."""
    b = RepoBuilder(root)
    r = Repo(b)
    b.write("prompts/style.md", "Write in plain English.\n")
    b.write(OLD, source(system(SYSTEM_1), line(USER, USER_1), line(REVIEW, REVIEW_1), LOG_LINE))
    r.shas["c1"] = b.commit("feat: draft service")
    b.write(OLD, source(system(SYSTEM_2), line(USER, USER_1), line(REVIEW, REVIEW_1), LOG_LINE))
    r.shas["c2"] = b.commit("feat: say who the drafts are for")
    b.write(OLD, source(line(USER, USER_1), line(REVIEW, REVIEW_1), system(SYSTEM_2), LOG_LINE))
    r.shas["c3"] = b.commit("refactor: move the system prompt down")
    b.write(
        OLD,
        source(
            line(USER, USER_1),
            line(USER, USER_2),
            line(REVIEW, REVIEW_1),
            system(SYSTEM_2),
            LOG_LINE,
        ),
    )
    r.shas["c4"] = b.commit("feat: a context message")
    b.rename(OLD, NEW)
    r.shas["c5"] = b.commit("refactor: drafting folder")
    b.write(
        NEW,
        source(
            line(USER, USER_1),
            line(USER, USER_2),
            line(REVIEW, REVIEW_1),
            system(SYSTEM_3),
            LOG_LINE,
        ),
    )
    r.shas["c6"] = b.commit("feat: ask for JSON")
    return r


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return build_repo(tmp_path / "service")


def api_for(root: Path, git: str = "git", scanner: FakeScanner | None = None) -> Api:
    return open_api(root, git, scanner=scanner or FakeScanner())


def rows(listed: dict[str, Any]) -> list[tuple[Any, ...]]:
    return [
        (p["id"], p["kind"], p["path"], p["line"], p["detected_by"], p["versions"])
        for p in listed["prompts"]
    ]


def test_code_prompts_are_listed_with_their_identity(repo: Repo) -> None:
    api = api_for(repo.builder.root)
    listed = api.get("prompts", at=api.sha())
    assert rows(listed) == [
        ("prompts/style.md", "file", "prompts/style.md", None, None, 1),
        # "static" since the 2026-12-07 calibration (a name saying "prompt" + instructions)
        (f"{NEW}#{USER}@1", "code", NEW, 4, "static", 1),
        (f"{NEW}#{USER}@2", "code", NEW, 5, "static", 1),
        (f"{NEW}#{REVIEW}", "code", NEW, 6, "uncertain", 1),
        (f"{NEW}#{SYSTEM}", "code", NEW, 7, "static", 3),
        # the log message (score below DROP_BELOW) is not listed
    ]
    system_row = listed["prompts"][-1]
    assert (system_row["language"], system_row["symbol"]) == ("csharp", SYSTEM)
    assert system_row["confidence"] == 1.0
    assert system_row["reasons"] == [
        "name: systemPrompt",
        "sink: client.messages.create (system)",
        "shape: instructions ('You are', 'Do not', 'Return JSON')",
    ]
    assert system_row["last_change"] == "2026-01-06T00:00:00Z"  # c6, the sixth commit's date
    assert system_row["modified"] is False
    review = listed["prompts"][3]
    assert (review["confidence"], review["reasons"]) == (
        0.5,
        ["name: reviewPrompt"],
    )  # 50 points since the 2026-12-07 calibration


def test_versions_follow_text_changes_moves_and_the_file_rename(repo: Repo) -> None:
    """c3 moved the string (same text) and c4 / c5 changed other lines or the file's path:
    no version; the history follows the rename back to the old path's ids."""
    api = api_for(repo.builder.root)
    got = api.get("versions", at=api.sha(), path=f"{NEW}#{SYSTEM}")
    assert (got["path"], got["id"], got["history_start"]) == (NEW, f"{NEW}#{SYSTEM}", "root")
    s = repo.shas
    # `path`: the file at that version; `id`: the prompt's id there (both follow the rename)
    rows = [(v["rev"], v["number"], v["path"], v["id"], v["blob"]) for v in got["versions"]]
    assert rows == [
        (s["c6"], 3, NEW, f"{NEW}#{SYSTEM}", repo.blob(s["c6"], NEW)),
        (s["c2"], 2, OLD, f"{OLD}#{SYSTEM}", repo.blob(s["c2"], OLD)),
        (s["c1"], 1, OLD, f"{OLD}#{SYSTEM}", repo.blob(s["c1"], OLD)),
    ]
    assert got["versions"][0]["subject"] == "feat: ask for JSON"


def test_a_repeated_symbol_is_numbered_and_keeps_its_history(repo: Repo) -> None:
    """Two strings in one symbol: @1 / @2 in source order. The first was the symbol's only one
    before c4 (id without @1) and keeps that history; the second starts at c4."""
    api = api_for(repo.builder.root)
    at = api.sha()
    first = api.get("versions", at=at, path=f"{NEW}#{USER}@1")
    assert [(v["rev"], v["id"]) for v in first["versions"]] == [(repo.shas["c1"], f"{OLD}#{USER}")]
    assert first["history_start"] == "root"
    second = api.get("versions", at=at, path=f"{NEW}#{USER}@2")
    assert [(v["rev"], v["id"]) for v in second["versions"]] == [
        (repo.shas["c4"], f"{OLD}#{USER}@2")
    ]
    assert second["history_start"] == "added"


def test_the_string_left_in_a_symbol_keeps_its_own_history(tmp_path: Path) -> None:
    """Codex P7a: a symbol held two strings (@1 USER_1, @2 USER_2); c2 removed the first. The
    one left (id without @n) is USER_2, unchanged since c1: its history is c1 alone, not
    USER_1 at c1 then a change to USER_2 at c2."""
    b = RepoBuilder(tmp_path / "r")
    path = "src/Svc.cs"
    b.write(path, source(line(USER, USER_1), line(USER, USER_2)))
    first = b.commit("two strings")
    b.write(path, source(line(USER, USER_2)))
    b.commit("drop the first")
    api = api_for(b.root)
    got = api.get("versions", at=api.sha(), path=f"{path}#{USER}")
    assert [(v["rev"], v["id"]) for v in got["versions"]] == [(first, f"{path}#{USER}@2")]
    assert got["history_start"] == "root"


def test_content_by_id_has_the_text_variables_and_code_around(repo: Repo) -> None:
    api = api_for(repo.builder.root)
    at, s = api.sha(), repo.shas
    got = api.get("content", at=at, path=f"{NEW}#{SYSTEM}", rev=s["c6"])
    assert (got["path"], got["id"], got["rev"], got["text"]) == (
        NEW,
        f"{NEW}#{SYSTEM}",
        s["c6"],
        SYSTEM_3,
    )
    assert got["blob"] == repo.blob(s["c6"], NEW)
    assert got["variables"] is None  # no placeholders: not a template
    assert got["tokens"]["estimate"] == len(SYSTEM_3.split())
    context = got["code_context"]
    assert (context["first_line"], context["string_first"], context["string_last"]) == (1, 7, 7)
    assert context["lines"][0] == "namespace Acme;"
    assert context["lines"][6] == system(SYSTEM_3)
    assert context["lines"][-1] == "}"  # the file's last line; no empty line after it

    user = api.get("content", at=at, path=f"{NEW}#{USER}@1", rev=s["c1"])
    assert user["text"] == "Question: {question}\nAnswer in one paragraph only."
    assert user["variables"]["variables"] == ["question"]


def test_content_by_the_id_a_version_lists(repo: Repo) -> None:
    """The versions list names each version by its id at that version (old path, no @1):
    content accepts that id with that version, as for a renamed prompt file."""
    api = api_for(repo.builder.root)
    at, s = api.sha(), repo.shas
    got = api.get("content", at=at, path=f"{OLD}#{SYSTEM}", rev=s["c1"])
    assert (got["path"], got["id"], got["text"]) == (OLD, f"{OLD}#{SYSTEM}", SYSTEM_1)
    assert api.get("content", at=at, path=f"{OLD}#{USER}", rev=s["c1"])["text"].startswith(
        "Question:"
    )
    # the old id with a version it does not name
    assert api.status("content", at=at, path=f"{OLD}#{SYSTEM}", rev=s["c6"]) == (404, "not_found")


def test_code_context_is_bounded(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    filler = [f"// line {i}" for i in range(30)]
    b.write("app.ts", "\n".join([*filler, line("app.prompt", REVIEW_1), *filler]) + "\n")
    sha = b.commit("first")
    api = api_for(b.root)
    got = api.get("content", at=api.sha(), path="app.ts#app.prompt", rev=sha)["code_context"]
    assert (got["first_line"], got["string_first"], got["string_last"]) == (
        31 - CONTEXT_LINES,
        31,
        31,
    )
    assert len(got["lines"]) == 2 * CONTEXT_LINES + 1
    assert got["lines"][0] == f"// line {30 - CONTEXT_LINES}"


def test_diff_two_code_versions_and_code_against_a_file(repo: Repo) -> None:
    api = api_for(repo.builder.root)
    at, s = api.sha(), repo.shas
    got = api.get(
        "diff",
        at=at,
        left_path=f"{OLD}#{SYSTEM}",
        left_rev=s["c1"],
        right_path=f"{NEW}#{SYSTEM}",
        right_rev=s["c6"],
    )
    assert [(ln["kind"], ln["text"]) for h in got["hunks"] for ln in h["lines"]] == [
        ("delete", SYSTEM_1),
        ("insert", SYSTEM_3),
    ]
    assert got["variables"] is None
    mixed = api.get(
        "diff",
        at=at,
        left_path="prompts/style.md",
        left_rev=s["c1"],
        right_path=f"{NEW}#{USER}@1",
        right_rev=s["c1"],
    )
    assert mixed["variables"]["variables"]["added"] == ["question"]
    assert mixed["summary"]["lines_added"] + mixed["summary"]["lines_changed"] >= 1


def test_ids_travel_url_encoded(repo: Repo) -> None:
    api = api_for(repo.builder.root)
    at = api.sha()
    url = f"{api.base}/versions?at={at}&path={quote(f'{NEW}#{SYSTEM}', safe='')}"
    r = api.client.get(url)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == f"{NEW}#{SYSTEM}"
    # an unencoded `#` starts the URL fragment: the path is then the file, not a prompt
    r = api.client.get(f"{api.base}/versions?at={at}&path={NEW}#{SYSTEM}")
    assert r.status_code == 404


def test_repo_config_confirms_and_ignores_by_id(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write(
        "app/llm.py",
        "\n".join(
            [
                line("app.llm.SYSTEM_PROMPT", SYSTEM_2, "sink=client.messages.create"),
                line("app.llm.label", "Plain words that no signal at all would ever pick up"),
                line("app.llm.review_prompt", REVIEW_1),
            ]
        ),
    )
    b.write(
        ".lite-prompt.toml",
        "[code]\n"
        'confirm = ["app/llm.py#app.llm.label"]\n'
        'ignore = ["app/llm.py#app.llm.SYSTEM_PROMPT"]\n',
    )
    b.commit("first")
    api = api_for(b.root)
    listed = api.get("prompts", at=api.sha())
    assert listed["config_source"] == "repo"
    got = {p["id"]: (p["detected_by"], p["reasons"]) for p in listed["prompts"]}
    assert got == {
        "app/llm.py#app.llm.label": ("config", ["negative: UI copy", CONFIRMED]),
        "app/llm.py#app.llm.review_prompt": ("uncertain", ["name: review_prompt"]),
    }


def test_code_scanning_can_be_switched_off(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("app/llm.py", line("app.llm.SYSTEM_PROMPT", SYSTEM_2, "sink=client.messages.create"))
    b.write(".lite-prompt.toml", "[code]\nenabled = false\n")
    b.commit("first")
    scanner = FakeScanner()
    api = api_for(b.root, scanner=scanner)
    assert api.get("prompts", at=api.sha())["prompts"] == []
    assert scanner.scans == {}


def test_a_symbol_rename_starts_a_new_history(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    b.write("a.py", line("a.PROMPT", REVIEW_1))
    b.commit("first")
    b.write("a.py", line("a.REVIEW_PROMPT", REVIEW_1))
    renamed = b.commit("rename the constant")
    api = api_for(b.root)
    got = api.get("versions", at=api.sha(), path="a.py#a.REVIEW_PROMPT")
    assert ([v["rev"] for v in got["versions"]], got["history_start"]) == ([renamed], "added")
    assert api.status("versions", at=api.sha(), path="a.py#a.PROMPT") == (404, "not_found")


def test_ids_that_collide_name_the_first_prompt(tmp_path: Path) -> None:
    """`m.a` twice gives `#m.a@1` / `#m.a@2`; a symbol spelled `m.a@2` gives the same id. Every
    id names one prompt: the first in source order keeps it."""
    b = RepoBuilder(tmp_path / "r")
    sink = "sink=client.messages.create"
    b.write("m.py", "\n".join(line(s, SYSTEM_2, sink) for s in ("m.a", "m.a@2", "m.a")))
    b.commit("first")
    api = api_for(b.root)
    listed = api.get("prompts", at=api.sha())["prompts"]
    assert [(p["id"], p["line"]) for p in listed] == [("m.py#m.a@1", 1), ("m.py#m.a@2", 2)]


def test_allow_list_refuses_ids_before_any_git_call(tmp_path: Path, repo: Repo) -> None:
    exe, log = recording_git(tmp_path)
    api = api_for(repo.builder.root, exe)
    at, s = api.sha(), repo.shas
    api.get("versions", at=at, path=f"{NEW}#{SYSTEM}")  # warms the snapshot's index
    calls = log.read_text()
    refused = [
        ("versions", {"at": at, "path": f"{NEW}#Acme.Nope"}),
        ("versions", {"at": at, "path": f"{NEW}#Acme.DraftService.Log.message"}),  # dropped
        ("versions", {"at": at, "path": NEW}),  # the source file is no prompt file
        ("versions", {"at": at, "path": f"{NEW}#{SYSTEM}@1"}),
        ("versions", {"at": at, "path": f"../{NEW}#{SYSTEM}"}),
        ("versions", {"at": at, "path": f"src/Acme/../Acme/Drafting/DraftService.cs#{SYSTEM}"}),
        ("versions", {"at": at, "path": f"--output=/tmp/x#{SYSTEM}"}),
        ("versions", {"at": at, "path": f"{OLD}#{SYSTEM}"}),  # a historical id is no prompt now
        ("content", {"at": at, "path": f"{NEW}#{SYSTEM}", "rev": s["c3"]}),  # not a version
        ("content", {"at": at, "path": f"{NEW}#{SYSTEM}", "rev": "HEAD"}),
        ("content", {"at": at, "path": f"{NEW}#{SYSTEM}", "rev": "--output=/tmp/x"}),
        ("content", {"at": at, "path": f"{NEW}#Acme.Nope", "rev": s["c6"]}),
        ("content", {"at": at, "path": f"{NEW}#{REVIEW}", "rev": s["c6"]}),  # not its version
        ("content", {"at": at, "path": f"{NEW}#{SYSTEM}", "rev": "WORKTREE"}),
        (
            "diff",
            {
                "at": at,
                "left_path": f"{NEW}#{SYSTEM}",
                "left_rev": s["c6"],
                "right_path": f"{NEW}#--output=x",
                "right_rev": s["c6"],
            },
        ),
    ]
    for endpoint, params in refused[:-2]:
        assert api.status(endpoint, **params) == (404, "not_found"), (endpoint, params)
    fingerprint = (
        "--no-pager -c core.quotepath=off -c core.fsmonitor=false "
        "for-each-ref --format=%(refname)%00%(objectname) refs/tags/"
    )
    new_calls = log.read_text()[len(calls) :].splitlines()
    assert new_calls == [fingerprint] * (len(refused) - 2)
    # WORKTREE asks git status about the prompt's own file (from the index), nothing else
    endpoint, params = refused[-2]
    assert api.status(endpoint, **params) == (404, "not_found")
    # the diff's left side is read (an allowed version) before its right side is refused
    endpoint, params = refused[-1]
    assert api.status(endpoint, **params) == (404, "not_found")
    for call in log.read_text()[len(calls) :].splitlines():
        assert "--output" not in call and "Acme.Nope" not in call and "#" not in call, call


def test_marks_on_code_prompts_compare_the_text(repo: Repo) -> None:
    """A tag off the main line where the file changed but the prompt's text did not: the mark
    does not say "differs"; one where the text changed: it does (design §8.3 on the text)."""
    b, s = repo.builder, repo.shas
    b.tag("v1.0")  # on the main line, at c6
    b.branch("side")
    b.write(NEW, b.read(NEW).replace("namespace Acme;", "namespace Acme; // side"))
    b.commit("side: comment")
    b.tag("v1.1-side-same")
    b.write(NEW, b.read(NEW).replace(SYSTEM_3, SYSTEM_3 + " Side."))
    b.commit("side: text")
    b.tag("v1.2-side-text")
    b.switch("main")
    b.merge("side", message="Merge side (ours)", strategy="ours")
    api = api_for(b.root)
    got = api.get("versions", at=api.sha(), path=f"{NEW}#{SYSTEM}")["versions"]
    assert got[0]["rev"] == s["c6"]
    assert got[0]["marks"] == [
        {"tag": "v1.2-side-text", "differs": True},
        {"tag": "v1.1-side-same", "differs": False},
        {"tag": "v1.0", "differs": False},
    ]
    listed = api.get("prompts", at=api.sha())["prompts"]
    assert {p["id"]: p["latest_mark"] for p in listed}[f"{NEW}#{SYSTEM}"] == "v1.2-side-text"


def test_working_copy_of_code_prompts(repo: Repo) -> None:
    b = repo.builder
    text = b.read(NEW)
    # system: text edited; review: string removed; user@1: moved below user@2 (same text)
    edited = text.replace(SYSTEM_3, SYSTEM_3 + " Keep it short.")
    edited = edited.replace(line(REVIEW, REVIEW_1) + "\n", "")
    first, second = line(USER, USER_1), line(USER, USER_2)
    edited = edited.replace(f"{first}\n{second}", f"{second}\n// moved\n{first}")
    b.write(NEW, edited)
    api = api_for(b.root)
    at = api.sha()
    modified = {p["id"]: p["modified"] for p in api.get("prompts", at=at)["prompts"]}
    assert modified == {
        "prompts/style.md": False,
        f"{NEW}#{USER}@1": True,  # the two strings swapped order: @1 is now USER_2's text
        f"{NEW}#{USER}@2": True,
        f"{NEW}#{REVIEW}": True,
        f"{NEW}#{SYSTEM}": True,
    }
    versions = api.get("versions", at=at, path=f"{NEW}#{SYSTEM}")["versions"]
    assert (versions[0]["rev"], versions[0]["kind"], versions[0]["path"], versions[0]["id"]) == (
        "WORKTREE",
        "worktree",
        NEW,
        f"{NEW}#{SYSTEM}",
    )
    content = api.get("content", at=at, path=f"{NEW}#{SYSTEM}", rev="WORKTREE")
    assert content["text"] == SYSTEM_3 + " Keep it short."
    assert content["blob"] is None
    assert content["code_context"]["string_first"] == 7
    review = api.get("versions", at=at, path=f"{NEW}#{REVIEW}")["versions"]
    assert review[0]["kind"] == "deleted"
    assert api.status("content", at=at, path=f"{NEW}#{REVIEW}", rev="WORKTREE") == (
        404,
        "not_found",
    )


def test_working_copy_move_without_a_text_change_is_not_modified(repo: Repo) -> None:
    b = repo.builder
    b.write(NEW, b.read(NEW).replace("{\n", "{\n    // a comment above\n", 1))
    api = api_for(b.root)
    listed = api.get("prompts", at=api.sha())["prompts"]
    assert [p["modified"] for p in listed] == [False] * 5


def test_full_walk_by_ids_writes_nothing(tmp_path: Path, repo: Repo) -> None:
    """Design §8.6 / AGENTS.md rule 1, extended to prompts in code: every endpoint over every
    id, version and the working copy leaves `.git/` byte- and mtime-identical."""
    b = repo.builder
    b.tag("v1.0", message="release")
    b.write(NEW, b.read(NEW).replace(SYSTEM_3, SYSTEM_3 + " Edited."))
    before = tree_state(b.root / ".git")
    api = api_for(b.root)
    at = api.sha()
    reads = 0
    for prompt in api.get("prompts", at=at)["prompts"]:
        for version in api.get("versions", at=at, path=prompt["id"])["versions"]:
            api.get("content", at=at, path=version["id"], rev=version["rev"])
            reads += 1
    assert reads == 1 + 1 + 1 + 1 + (3 + 1)  # style, user@1, user@2, review, system (+ WORKTREE)
    api.get(
        "diff",
        at=at,
        left_path=f"{NEW}#{SYSTEM}",
        left_rev=repo.shas["c1"],
        right_path=f"{NEW}#{SYSTEM}",
        right_rev="WORKTREE",
    )
    assert tree_state(b.root / ".git") == before


def test_each_blob_is_read_and_scanned_once(tmp_path: Path) -> None:
    """Design §18.4 caching: 2 000 source files are read in one `cat-file --batch` and scanned
    once each; listing again reads nothing; a new snapshot that changed one file scans only
    that file's new blob."""
    b = RepoBuilder(tmp_path / "big")
    for i in range(2000):
        body = f"// file {i}\n"
        if i % 200 == 0:
            body += line(f"big.m{i}.SYSTEM_PROMPT", SYSTEM_2, "sink=client.messages.create")
        b.write(f"src/m{i // 100}/f{i}.py", body)
    b.commit("first")
    exe, log = recording_git(tmp_path)
    scanner = FakeScanner()
    api = api_for(b.root, exe, scanner)
    started = time.monotonic()
    listed = api.get("prompts", at=api.sha())
    elapsed = time.monotonic() - started
    assert len(listed["prompts"]) == 10
    assert len(scanner.scans) == 2000 and set(scanner.scans.values()) == {1}
    batches = [c for c in log.read_text().splitlines() if c.endswith("cat-file --batch")]
    assert len(batches) == 1
    assert elapsed < 10, f"listing 2 000 source files took {elapsed:.1f} s"

    api.get("prompts", at=api.sha())  # same snapshot: the cached index
    assert sum(scanner.scans.values()) == 2000

    b.write("src/m0/f0.py", b.read("src/m0/f0.py").replace("Do not", "Never"))
    b.commit("edit one prompt")
    listed = api.get("prompts", at=api.sha())
    assert sum(scanner.scans.values()) == 2001  # only the new blob; its old one was cached
    assert scanner.times("src/m0/f0.py") == 2
    versions = {p["id"]: p["versions"] for p in listed["prompts"]}
    assert versions["src/m0/f0.py#big.m0.SYSTEM_PROMPT"] == 2


def test_code_prompts_of_a_github_source_fetch_their_blobs_on_demand(tmp_path: Path) -> None:
    """A cache clone is blobless (design §6): scanning reads the source files' blobs through
    the clone's own git settings, fetching only what the `[code]` rules select."""
    b = RepoBuilder(tmp_path / "work")
    b.write("app/llm.py", line("app.llm.SYSTEM_PROMPT", SYSTEM_1, "sink=client.messages.create"))
    b.write("tests/test_llm.py", line("tests.SYSTEM_PROMPT", SYSTEM_2, "sink=llm.invoke"))
    first = b.commit("first")
    b.write("app/llm.py", line("app.llm.SYSTEM_PROMPT", SYSTEM_2, "sink=client.messages.create"))
    second = b.commit("second")
    bare_remote(tmp_path / "remotes", "owner", "svc", b)
    repos = Repos(github=settings_for(tmp_path))
    detail = repos.open_github("owner/svc")
    clone = clone_dir(tmp_path, repo="svc")
    assert objects(clone, "blob") == 0
    api = Api(repos, detail.repo_id, FakeScanner())
    listed = api.get("prompts", at=detail.sha)["prompts"]
    assert [(p["id"], p["versions"]) for p in listed] == [("app/llm.py#app.llm.SYSTEM_PROMPT", 2)]
    revs = api.get("versions", at=detail.sha, path=listed[0]["id"])["versions"]
    assert [v["rev"] for v in revs] == [second, first]
    assert objects(clone, "blob") == 2  # app/llm.py's two versions; the test file is excluded


def test_a_github_source_fetches_the_missing_source_blobs_in_one_batch(tmp_path: Path) -> None:
    """On a blobless cache clone, the first listing fetches every selected source file's blob in
    one request (one new promisor pack), not one lazy fetch per file (one pack each): a repo
    with hundreds of source files would otherwise take minutes to list."""
    b = RepoBuilder(tmp_path / "work")
    for n in range(6):
        b.write(f"app/m{n}.py", line(f"app.m{n}.SYSTEM_PROMPT", SYSTEM_1, "sink=llm.invoke"))
    b.commit("first")
    bare_remote(tmp_path / "remotes", "owner", "svc", b)
    repos = Repos(github=settings_for(tmp_path))
    detail = repos.open_github("owner/svc")
    packs = clone_dir(tmp_path, repo="svc") / ".git" / "objects" / "pack"
    before = len(list(packs.glob("*.promisor")))
    api = Api(repos, detail.repo_id, FakeScanner())
    assert len(api.get("prompts", at=detail.sha)["prompts"]) == 6
    assert len(list(packs.glob("*.promisor"))) - before == 1


def test_large_and_binary_source_files_are_not_scanned(tmp_path: Path) -> None:
    b = RepoBuilder(tmp_path / "r")
    prompt = line("big.SYSTEM_PROMPT", SYSTEM_2, "sink=client.messages.create")
    b.write("big.py", prompt + "\n" + "x = 1\n" * 200_000)  # 1.2 MB
    b.write("bin.py", "\x00" + prompt)
    b.write("ok.py", prompt)
    b.commit("first")
    scanner = FakeScanner()
    api = api_for(b.root, scanner=scanner)
    assert [p["id"] for p in api.get("prompts", at=api.sha())["prompts"]] == [
        "ok.py#big.SYSTEM_PROMPT"
    ]
    assert scanner.times("big.py") == 0 and scanner.times("bin.py") == 0


def cap_repo(root: Path, files: int) -> RepoBuilder:
    """A prompt file and `files` C# sources, each holding one system prompt."""
    b = RepoBuilder(root)
    b.write("prompts/style.md", "Write in plain English.\n")
    for i in range(files):
        b.write(f"src/S{i}.cs", source(system(f"{SYSTEM_1} Case {i}.")))
    b.commit("many sources")
    return b


def test_over_the_scan_cap_no_source_is_read_and_the_list_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Design §19.2: over MAX_SOURCE_FILES selected source files at a snapshot, prompts in code
    are skipped (no source read or scanned) and config_error says why; prompt files stay."""
    from lite_prompt import discovery

    assert discovery.MAX_SOURCE_FILES == 5_000
    monkeypatch.setattr(discovery, "MAX_SOURCE_FILES", 2)
    scanner = FakeScanner()
    api = open_api(cap_repo(tmp_path / "r", 3).root, scanner=scanner)
    listed = api.get("prompts", at=api.sha())
    assert [(p["id"], p["kind"]) for p in listed["prompts"]] == [("prompts/style.md", "file")]
    assert listed["config_error"] == (
        "3 source files match [code], over the limit of 2: prompts in code are not listed "
        "(narrow [code] include in .lite-prompt.toml)"
    )
    assert scanner.scans == {}


def test_at_the_scan_cap_prompts_in_code_are_listed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lite_prompt import discovery

    monkeypatch.setattr(discovery, "MAX_SOURCE_FILES", 3)
    api = open_api(cap_repo(tmp_path / "r", 3).root, scanner=FakeScanner())
    listed = api.get("prompts", at=api.sha())
    assert sum(p["kind"] == "code" for p in listed["prompts"]) == 3
    assert listed["config_error"] is None
