"""The draft routes (design §21.3, §21.6): diff, analyze and patch on text the browser sends. A
draft is never echoed, never written; a known side goes through the allow-list like `GET /diff`;
a draft's size and label are checked before any git call; served mode limits draft requests per
address."""

import subprocess
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from lite_prompt.contracts import MAX_DRAFT_CHARS
from lite_prompt.drafts import make_patch
from lite_prompt.server.app import create_app
from lite_prompt.server.guard import Served
from lite_prompt.sources import Repos
from tests.api import BASE, TOKEN, Api, open_api
from tests.fake_scanner import FakeScanner
from tests.fakes import recording_git
from tests.integration.test_read_only import tree_state
from tests.remotes import settings_for
from tests.repo_builder import RepoBuilder

WRITE = {"origin": BASE, "x-lite-prompt-token": TOKEN}
PATH = "prompts/a.j2"
V1 = "Hello {{ name }}\n"  # the `built` fixture's text
V2 = "Hello {{ name }}, here is {{ title }}\nBe brief.\n"
CODE_FILE = "app/llm.py"
CODE_ID = f"{CODE_FILE}#app.llm.SYSTEM_PROMPT"
CODE_TEXT = "You are a careful assistant. Answer {question} only. Do not guess."


@pytest.fixture
def two(built: tuple[RepoBuilder, str]) -> tuple[RepoBuilder, str, str]:
    """`built` plus a second version of prompts/a.j2; (builder, v1 sha, v2 sha)."""
    builder, v1 = built
    builder.write(PATH, V2)
    return builder, v1, builder.commit("second")


def post(api: Api, route: str, body: dict[str, Any], **headers: str) -> httpx2.Response:
    return api.client.post(f"{api.base}/draft/{route}", json=body, headers={**WRITE, **headers})


def error_code(r: httpx2.Response) -> tuple[int, str]:
    code: str = r.json()["error"]["code"]
    return r.status_code, code


def code_repo(root: Path) -> tuple[RepoBuilder, str]:
    """One prompt in code (fake scanner syntax, tests/fake_scanner.py); (builder, sha)."""
    b = RepoBuilder(root)
    attrs = "sink=client.messages.create keyword=system"
    b.write(CODE_FILE, f"    PROMPT app.llm.SYSTEM_PROMPT [{attrs}]: {CODE_TEXT}\n")
    return b, b.commit("feat: system prompt")


# --- diff -------------------------------------------------------------------------------------


def test_draft_diff_equals_get_diff(two: tuple[RepoBuilder, str, str]) -> None:
    builder, v1, v2 = two
    api = open_api(builder.root)
    at = api.sha()
    got = api.get(
        "diff", at=at, left_path=PATH, left_rev=v1, right_path=PATH, right_rev=v2, context="3"
    )
    r = post(
        api,
        "diff",
        {"at": at, "left": {"path": PATH, "rev": v1}, "right": {"path": PATH, "text": V2}},
    )
    assert r.status_code == 200, r.text
    drafted = r.json()
    assert drafted["left"] == {"path": PATH, "rev": v1}
    assert drafted["right"] == {"path": PATH, "draft": True}
    assert {k: v for k, v in drafted.items() if k not in ("left", "right")} == {
        k: v for k, v in got.items() if k not in ("left", "right")
    }
    # the comparison is not vacuous: the versions do differ, in lines, variables and tokens
    assert drafted["summary"]["lines_added"] == 1 and drafted["summary"]["lines_changed"] == 1
    assert drafted["variables"]["variables"]["added"] == ["title"]
    assert drafted["tokens"] == {
        "left": {"estimate": 4, "encoding": "o200k_base", "reason": None},
        "right": {"estimate": 11, "encoding": "o200k_base", "reason": None},
    }


def test_draft_side_not_echoed(two: tuple[RepoBuilder, str, str]) -> None:
    builder, _, v2 = two
    api = open_api(builder.root)
    marker = "UNIQUE-DRAFT-WORDS"
    text = f"Hello {{{{ name }}}}\n{marker} one\nBe brief.\n"
    r = post(
        api,
        "diff",
        {
            "at": api.sha(),
            "left": {"path": "drafts/mine.j2", "text": text},
            "right": {"path": PATH, "rev": v2},
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["left"] == {"path": "drafts/mine.j2", "draft": True}
    assert body["right"] == {"path": PATH, "rev": v2}
    hunk_texts = [line["text"] for hunk in body["hunks"] for line in hunk["lines"]]
    assert f"{marker} one" in hunk_texts
    assert marker not in str({k: v for k, v in body.items() if k != "hunks"})
    assert r.text.count(marker) == 1  # once, in its hunk line


def test_draft_diff_with_a_code_prompt_side_reads_placeholders(tmp_path: Path) -> None:
    builder, sha = code_repo(tmp_path / "svc")
    api = open_api(builder.root, scanner=FakeScanner())
    r = post(
        api,
        "diff",
        {
            "at": api.sha(),
            "left": {"path": CODE_ID, "rev": sha},
            "right": {"path": CODE_ID, "text": CODE_TEXT + " Cite {source}."},
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["variables"]["variables"] == {
        "added": ["source"],
        "removed": [],
        "unchanged": ["question"],
    }


def test_draft_side_is_read_as_its_label_names_it(tmp_path: Path) -> None:
    """A draft's variables are read as its own label says (the editor's analyze reads it the
    same way), whatever the known side is: a file label against a prompt in code reads no
    placeholders."""
    builder, sha = code_repo(tmp_path / "svc")
    api = open_api(builder.root, scanner=FakeScanner())
    at = api.sha()
    text = "Answer {question} from {source}."
    r = post(
        api,
        "diff",
        {"at": at, "left": {"path": CODE_ID, "rev": sha}, "right": {"path": "x.txt", "text": text}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["variables"]["variables"] == {
        "added": [],
        "removed": ["question"],
        "unchanged": [],
    }
    analyzed = post(api, "analyze", {"at": at, "path": "x.txt", "text": text})
    assert analyzed.json()["variables"] is None


def test_a_hash_in_a_prompt_files_path_is_no_prompt_in_code(tmp_path: Path) -> None:
    """Final review M4: a label is a prompt in code only when it is the id of one at the
    snapshot; a prompt file whose path has a `#` stays a template, as its content is read."""
    builder = RepoBuilder(tmp_path / "hashes")
    hashed = "prompts/c#-tips.j2"
    builder.write(hashed, "Tips for {{ name }}\n")
    sha = builder.commit("first")
    api = open_api(builder.root)
    at = api.sha()
    known = api.get("content", at=at, path=hashed, rev=sha)
    assert known["variables"]["variables"] == ["name"]
    text = "Tips for {{ name }} on {topic}\n"
    analyzed = post(api, "analyze", {"at": at, "path": hashed, "text": text})
    assert analyzed.status_code == 200, analyzed.text
    assert analyzed.json()["variables"]["variables"] == ["name"]
    r = post(
        api,
        "diff",
        {"at": at, "left": {"path": hashed, "rev": sha}, "right": {"path": hashed, "text": text}},
    )
    assert r.status_code == 200, r.text
    assert r.json()["variables"]["variables"] == {
        "added": [],
        "removed": [],
        "unchanged": ["name"],
    }


def test_two_draft_sides_400(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    api = open_api(builder.root)
    r = post(
        api,
        "diff",
        {
            "at": api.sha(),
            "left": {"path": PATH, "text": "a\n"},
            "right": {"path": PATH, "text": "b\n"},
        },
    )
    assert error_code(r) == (400, "bad_request")
    assert r.json()["error"]["message"] == "at most one side of a draft diff is a draft"


def test_unknown_rev_404_before_anything(tmp_path: Path, built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    exe, log = recording_git(tmp_path)
    api = open_api(builder.root, exe)
    at = api.sha()
    api.get("versions", at=at, path=PATH)  # the snapshot's index is built
    log.write_text("")
    draft = {"path": PATH, "text": "Hi\n"}
    for side in (
        {"path": PATH, "rev": "0" * 40},  # a made-up sha
        {"path": "../../etc/passwd", "rev": sha},  # not a prompt
        {"path": PATH, "rev": "HEAD"},  # a ref name, never a rev
    ):
        r = post(api, "diff", {"at": at, "left": side, "right": draft})
        assert error_code(r) == (404, "not_found"), side
        r = post(api, "patch", {"at": at, "base": side, "path": PATH, "text": "Hi\n"})
        assert error_code(r) == (404, "not_found"), side
    # refused from the cached index: the only git call per request is the index cache's tag
    # fingerprint, a fixed command (as tests/integration/test_history_api.py's allow-list test)
    fingerprint = (
        "--no-pager -c core.quotepath=off -c core.fsmonitor=false "
        "for-each-ref --format=%(refname)%00%(objectname) refs/tags/"
    )
    assert log.read_text().splitlines() == [fingerprint] * 6


def test_unknown_snapshot_404(built: tuple[RepoBuilder, str]) -> None:
    builder, sha = built
    api = open_api(builder.root)
    draft = {"path": PATH, "text": "Hi\n"}
    for route, body in (
        ("diff", {"at": "HEAD", "left": {"path": PATH, "rev": sha}, "right": draft}),
        ("analyze", {"at": "HEAD", "path": PATH, "text": "Hi\n"}),
        ("patch", {"at": "HEAD", "base": None, "path": PATH, "text": "Hi\n"}),
    ):
        assert error_code(post(api, route, body)) == (404, "not_found"), route


def bodies(at: str, sha: str, text: str, label: str) -> dict[str, dict[str, Any]]:
    """One body per draft route carrying `text` at `label`, with a known side where it has one."""
    return {
        "diff": {
            "at": at,
            "left": {"path": PATH, "rev": sha},
            "right": {"path": label, "text": text},
        },
        "analyze": {"at": at, "path": label, "text": text},
        "patch": {"at": at, "base": {"path": PATH, "rev": sha}, "path": label, "text": text},
    }


@pytest.mark.parametrize("route", ["diff", "analyze", "patch"])
def test_draft_too_large_400(tmp_path: Path, built: tuple[RepoBuilder, str], route: str) -> None:
    builder, sha = built
    exe, log = recording_git(tmp_path)
    api = open_api(builder.root, exe)
    at = api.sha()
    log.write_text("")
    r = post(api, route, bodies(at, sha, "x" * (MAX_DRAFT_CHARS + 1), PATH)[route])
    assert error_code(r) == (400, "draft_too_large")
    assert log.read_text() == ""  # before any git call, the index's included
    at_cap = post(api, route, bodies(at, sha, "x" * MAX_DRAFT_CHARS, PATH)[route])
    assert at_cap.status_code == 200, at_cap.text


@pytest.mark.parametrize("route", ["diff", "analyze", "patch"])
@pytest.mark.parametrize("label", ["../x.j2", "/etc/x.j2", "a//b.j2", "", 'a"b.j2', "a\nb.j2"])
def test_bad_label_400(
    tmp_path: Path, built: tuple[RepoBuilder, str], route: str, label: str
) -> None:
    builder, sha = built
    exe, log = recording_git(tmp_path)
    api = open_api(builder.root, exe)
    at = api.sha()
    log.write_text("")
    r = post(api, route, bodies(at, sha, "Hi\n", label)[route])
    assert error_code(r) == (400, "bad_request")
    assert log.read_text() == ""


@pytest.mark.parametrize("route", ["diff", "analyze", "patch"])
def test_checks_in_order_cap_label_allow_list(
    tmp_path: Path, built: tuple[RepoBuilder, str], route: str
) -> None:
    """Design §21.6: the size cap speaks first, then the label, then the allow-list; none of
    them runs git."""
    builder, _ = built
    exe, log = recording_git(tmp_path)
    api = open_api(builder.root, exe)
    at = api.sha()
    log.write_text("")
    unknown = "0" * 40  # not a version: the allow-list would say 404
    big = "x" * (MAX_DRAFT_CHARS + 1)
    assert error_code(post(api, route, bodies(at, unknown, big, "../x")[route])) == (
        400,
        "draft_too_large",
    )
    assert error_code(post(api, route, bodies(at, unknown, "Hi\n", "../x")[route])) == (
        400,
        "bad_request",
    )
    assert log.read_text() == ""


# --- analyze ----------------------------------------------------------------------------------


def test_draft_analyze(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    api = open_api(builder.root)
    at = api.sha()

    def analyze(path: str, text: str) -> Any:
        r = post(api, "analyze", {"at": at, "path": path, "text": text})
        assert r.status_code == 200, r.text
        return r.json()

    template = analyze("drafts/new.j2", "Hi {{ user.name }} and {{ topic | upper }}\n")
    assert template["tokens"] == {"estimate": 10, "encoding": "o200k_base", "reason": None}
    assert template["variables"] == {
        "variables": ["topic", "user"],
        "attributes": ["user.name"],
        "references": [],
        "dynamic_references": 0,
        "filters": ["upper"],
        "parse_error": None,
    }
    assert analyze("notes/plain.txt", "Just words, {not} a template.\n") == {
        "tokens": {"estimate": 5, "encoding": "o200k_base", "reason": None},
        "variables": None,
    }
    # a `path#symbol` label naming no prompt in code at the snapshot: file rules (final review
    # M4; prompts in code: test_draft_analyze_of_a_prompt_in_code)
    assert analyze(CODE_ID, "Answer {question} from {ctx.doc}.")["variables"] is None


def test_draft_analyze_of_a_prompt_in_code(tmp_path: Path) -> None:
    """A prompt in code's id (its edit draft's label): placeholders, as its content's variables."""
    builder, _ = code_repo(tmp_path / "svc")
    api = open_api(builder.root, scanner=FakeScanner())
    body = {"at": api.sha(), "path": CODE_ID, "text": "Answer {question} from {ctx.doc}."}
    r = post(api, "analyze", body)
    assert r.status_code == 200, r.text
    code = r.json()
    assert (code["variables"]["variables"], code["variables"]["attributes"]) == (
        ["ctx", "question"],
        ["ctx.doc"],
    )


# --- patch ------------------------------------------------------------------------------------


def apply_check(root: Path, patch: str) -> None:
    done = subprocess.run(
        ["git", "apply", "--check", "-"],
        cwd=root,
        input=patch.encode(),
        capture_output=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr.decode()


def test_patch_version_base(two: tuple[RepoBuilder, str, str]) -> None:
    builder, v1, v2 = two
    api = open_api(builder.root)
    text = V2.replace("brief", "short")
    r = post(
        api,
        "patch",
        {"at": api.sha(), "base": {"path": PATH, "rev": v2}, "path": PATH, "text": text},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "text/x-diff; charset=utf-8"
    assert r.headers["content-disposition"] == 'attachment; filename="a.j2.patch"'
    assert r.text == make_patch(PATH, V2, text)
    apply_check(builder.root, r.text)
    # an older base is read at that version, not at the snapshot
    old = post(
        api,
        "patch",
        {"at": api.sha(), "base": {"path": PATH, "rev": v1}, "path": PATH, "text": text},
    )
    assert old.text == make_patch(PATH, V1, text)


def test_patch_new_file(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    api = open_api(builder.root)
    r = post(
        api,
        "patch",
        {"at": api.sha(), "base": None, "path": "prompts/summary.txt", "text": "Sum up.\n"},
    )
    assert r.status_code == 200, r.text
    assert r.text == make_patch("prompts/summary.txt", None, "Sum up.\n")
    assert r.headers["content-disposition"] == 'attachment; filename="summary.txt.patch"'
    apply_check(builder.root, r.text)


def test_patch_filename_not_ascii(built: tuple[RepoBuilder, str]) -> None:
    """A label outside ASCII cannot go in a plain header value: RFC 6266's `filename*`."""
    builder, _ = built
    api = open_api(builder.root)
    r = post(api, "patch", {"at": api.sha(), "base": None, "path": "提示/摘要.txt", "text": "好\n"})
    assert r.status_code == 200, r.text
    # an ASCII `filename` first for clients without RFC 6266 §4.3 `filename*` support
    assert r.headers["content-disposition"] == (
        "attachment; filename=\"draft.patch\"; filename*=UTF-8''%E6%91%98%E8%A6%81.txt.patch"
    )


def test_patch_code_prompt_400(tmp_path: Path) -> None:
    builder, sha = code_repo(tmp_path / "svc")
    api = open_api(builder.root, scanner=FakeScanner())
    at = api.sha()
    for rev in (sha, "WORKTREE"):
        if rev == "WORKTREE":
            builder.write(CODE_FILE, builder.read(CODE_FILE).replace("guess", "invent"))
        r = post(
            api,
            "patch",
            {"at": at, "base": {"path": CODE_ID, "rev": rev}, "path": CODE_FILE, "text": "x\n"},
        )
        assert error_code(r) == (400, "not_a_file"), rev


@pytest.mark.parametrize("label", [CODE_ID, f"{CODE_FILE}#app.llm.SYSTEM_PROMPT@2"])
def test_new_patch_for_a_code_id_400(built: tuple[RepoBuilder, str], label: str) -> None:
    """A new prompt is a file: a label naming a prompt in code (`path#symbol`) has no patch."""
    builder, _ = built
    api = open_api(builder.root)
    r = post(api, "patch", {"at": api.sha(), "base": None, "path": label, "text": "x\n"})
    assert error_code(r) == (400, "not_a_file")


def test_patch_worktree_base(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    on_disk = "Hello {{ name }}, edited on disk\n"
    builder.write(PATH, on_disk)
    api = open_api(builder.root)
    text = on_disk.replace("disk", "the page")
    r = post(
        api,
        "patch",
        {"at": api.sha(), "base": {"path": PATH, "rev": "WORKTREE"}, "path": PATH, "text": text},
    )
    assert r.status_code == 200, r.text
    assert r.text == make_patch(PATH, on_disk, text)
    assert "-Hello {{ name }}, edited on disk\n" in r.text
    apply_check(builder.root, r.text)  # against the working copy, as the owner would apply it


# --- nothing written, read-only, rate limit --------------------------------------------------


def test_draft_writes_nothing(tmp_path: Path, remote: tuple[RepoBuilder, Path]) -> None:
    """A local repo and a GitHub cache clone: the three routes leave every file under the cache
    dir and the local repo (working copy and .git) byte- and mtime-identical."""
    builder, _ = remote
    repos = Repos(github=settings_for(tmp_path))
    local = repos.open_local(builder.root).repo_id
    cached = repos.open_github("owner/lite-rag").repo_id
    apis = [Api(repos, local), Api(repos, cached)]
    calls: list[tuple[Api, str, dict[str, Any]]] = []
    for api in apis:
        at = api.sha()
        sha = api.get("versions", at=at, path=PATH)["versions"][0]["rev"]
        api.get("content", at=at, path=PATH, rev=sha)  # the blob is local: no lazy fetch later
        for route, body in bodies(at, sha, "Draft {{ x }}\n", "prompts/new.j2").items():
            calls.append((api, route, body))
        calls.append((api, "patch", {"at": at, "base": None, "path": "p/n.txt", "text": "n\n"}))
    before = (tree_state(tmp_path / "cache"), tree_state(builder.root))
    assert before[0] and before[1]
    for api, route, body in calls:
        r = post(api, route, body)
        assert r.status_code == 200, (route, r.text)
    assert (tree_state(tmp_path / "cache"), tree_state(builder.root)) == before


@pytest.mark.parametrize(
    "route", ["draft/Diff", "draft/d1", "draft/diff/extra", "draft/other", "draft/diff%0A"]
)
def test_draft_lookalike_paths_keep_the_4k_body_cap(route: str) -> None:
    """Only the draft routes themselves take a large body; the guard learns them from the app."""
    client = TestClient(
        create_app(Repos(), token=TOKEN, static_dir=None, origins={BASE}), base_url=BASE
    )
    body = {"at": "x", "path": PATH, "text": "a" * 5000}
    r = client.post(f"/api/repos/r1/{route}", json=body, headers=WRITE)
    assert error_code(r) == (413, "too_large")
    assert "4096" in r.json()["error"]["message"]
    passed = client.post("/api/repos/r1/draft/analyze", json=body, headers=WRITE)
    assert error_code(passed) == (404, "not_found")  # past the guard: no repo r1


PUBLIC = "https://prompts.example.org"
PROXY = "p" * 40
SERVED = {
    "host": "prompts.example.org",
    "x-lite-prompt-proxy": PROXY,
    "origin": PUBLIC,
    "x-lite-prompt-token": TOKEN,
}


def test_served_draft_rate_limit(two: tuple[RepoBuilder, str, str]) -> None:
    builder, _, v2 = two
    repos = Repos()
    repo_id = repos.open_local(builder.root).repo_id
    app = create_app(
        repos, token=TOKEN, static_dir=None, origins=set(), served=Served(PUBLIC, PROXY)
    )
    client = TestClient(app, base_url=PUBLIC)
    at = repos.get(repo_id).sha
    routes = bodies(at, v2, "Hi {{ x }}\n", PATH)

    def send(route: str, address: str) -> httpx2.Response:
        return client.post(
            f"/api/repos/{repo_id}/draft/{route}",
            json=routes[route],
            headers={**SERVED, "x-forwarded-for": address},
        )

    for n in range(60):  # one limit across the three routes
        r = send(("diff", "analyze", "patch")[n % 3], "203.0.113.7")
        assert r.status_code == 200, (n, r.text)
    refused = send("analyze", "203.0.113.7")
    assert refused.json() == {
        "error": {
            "code": "rate_limited",
            "message": "at most 60 draft requests a minute from one address; try again shortly",
        }
    }
    assert refused.status_code == 429
    assert send("analyze", "203.0.113.8").status_code == 200


def test_local_drafts_are_not_rate_limited(built: tuple[RepoBuilder, str]) -> None:
    builder, _ = built
    api = open_api(builder.root)
    body = {"at": api.sha(), "path": PATH, "text": "Hi\n"}
    codes = [post(api, "analyze", body).status_code for _ in range(70)]
    assert codes == [200] * 70
