"""Served mode's open box (design §19, P8 acceptance): a visitor opens any public GitHub repo
within the `[open]` limits. Real git against local bare repos through a `file://` base; the clock
is injected; nothing touches the network (AGENTS.md rule 8)."""

import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lite_prompt.deploy_config import OpenConfig
from lite_prompt.errors import GitError
from lite_prompt.git import Git
from lite_prompt.github import ANONYMOUS_ENV, GitHubSettings
from lite_prompt.history import History
from lite_prompt.server.app import create_app
from lite_prompt.server.guard import Served
from lite_prompt.server.run import TimedRefresh, review_pass
from lite_prompt.sources import RECENT_VISITORS, UNAVAILABLE, Repos, Snapshot, repo_id_for
from lite_prompt.tokens import FakeCounter
from lite_prompt.visitors import MAX_WAITERS, Visitors
from tests.api import BASE, client_for
from tests.fake_scanner import FakeScanner
from tests.fakes import fake_git
from tests.remotes import SECRET, advance, age, bare_remote, clone_dir, settings_for
from tests.repo_builder import RepoBuilder

PUBLIC = "https://prompts.example.org"
PROXY = "p" * 40
WRITE = {
    "host": "prompts.example.org",
    "x-lite-prompt-proxy": PROXY,
    "origin": PUBLIC,
    "x-lite-prompt-token": "tok",
}
READ = {"host": "prompts.example.org", "x-lite-prompt-proxy": PROXY}
PINNED = "owner/lite-rag"


class Clock:
    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


def public_repo(tmp_path: Path, owner: str, repo: str, text: str = "Hi {{ who }}\n") -> RepoBuilder:
    """A public repo owner/repo under tmp_path/remotes with one prompt file; its builder."""
    builder = RepoBuilder(tmp_path / "src" / owner / repo)
    builder.write("prompts/a.j2", text)
    builder.commit("first")
    bare_remote(tmp_path / "remotes", owner, repo, builder)
    return builder


class Site:
    """A served app with the open box: a pinned repo (owner/lite-rag), visitors, a clock."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        git: str = "git",
        token: str = "",
        clock: Clock | None = None,
        open_config: OpenConfig | None = None,
        pinned: bool = True,
    ) -> None:
        self.clock = clock or Clock()
        self.repos = Repos(git_executable=git, github=settings_for(tmp_path, token=token))
        if pinned:
            self.pinned = self.repos.open_github(PINNED).repo_id
        config = open_config or OpenConfig(enabled=True)
        self.visitors = Visitors(self.repos, config, clock=self.clock)
        app = create_app(
            self.repos,
            token="tok",
            static_dir=None,
            origins=set(),
            served=Served(PUBLIC, PROXY),
            visitors=self.visitors,
        )
        self.client = TestClient(app, base_url=PUBLIC)

    def open(self, source: str, ip: str = "203.0.113.7", **body: str) -> Any:
        headers = {**WRITE, "x-forwarded-for": ip}
        return self.client.post("/api/repos", headers=headers, json={"source": source, **body})

    def listed(self) -> list[tuple[str, bool]]:
        r = self.client.get("/api/repos", headers=READ)
        assert r.status_code == 200, r.text
        return [(s["source"], s["pinned"]) for s in r.json()]


def env_git(tmp_path: Path, before: str = "") -> tuple[str, Path]:
    """The real git, after logging each call's argv and environment to the returned file."""
    log = tmp_path / "git-env.log"
    log.touch()
    body = (
        f'echo "ARGV $*" >> "{log}"\nenv >> "{log}"\necho "END" >> "{log}"\n{before}\nexec git "$@"'
    )
    return fake_git(tmp_path, "envgit", body), log


def clone_calls(log: Path, name: str) -> list[str]:
    """Each logged clone of a repo named `name`: its argv line and environment."""
    calls = log.read_text().split("END\n")
    return [
        c
        for c in calls
        if c.startswith("ARGV ") and " clone " in (argv := c.splitlines()[0]) and name in argv
    ]


# --- opening -------------------------------------------------------------------------------


def test_public_repo_opens_unpinned_and_is_listed_after_the_pinned_ones(
    tmp_path: Path, remote: object
) -> None:
    builder = public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path)
    r = site.open("https://github.com/Other/Notes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["kind"], body["source"], body["pinned"]) == (
        "github",
        "github.com/other/notes",
        False,
    )
    assert body["sha"] == builder.git("rev-parse", "HEAD").strip()
    assert site.listed() == [("github.com/owner/lite-rag", True), ("github.com/other/notes", False)]
    prompts = site.client.get(
        f"/api/repos/{body['repo_id']}/prompts", headers=READ, params={"at": body["sha"]}
    )
    assert [p["path"] for p in prompts.json()["prompts"]] == ["prompts/a.j2"]
    assert (clone_dir(tmp_path, "other", "notes") / ".git").is_dir()


def test_opening_a_configured_repo_returns_it_pinned(tmp_path: Path, remote: object) -> None:
    site = Site(tmp_path)
    r = site.open("Owner/Lite-Rag", ref="nope")
    assert r.status_code == 200, r.text
    assert (r.json()["repo_id"], r.json()["pinned"], r.json()["ref"]) == (site.pinned, True, "HEAD")
    assert site.listed() == [("github.com/owner/lite-rag", True)]


@pytest.mark.parametrize("source", ["/etc", ".", "../owner/lite-rag", "owner/repo/extra"])
def test_served_mode_opens_github_sources_only(tmp_path: Path, remote: object, source: str) -> None:
    site = Site(tmp_path)
    r = site.open(source)
    assert r.status_code == 400
    assert r.json()["error"]["message"].startswith("only a public GitHub repository")
    assert source not in r.text  # the visitor's text is not echoed
    assert site.listed() == [("github.com/owner/lite-rag", True)]


def test_served_without_open_enabled_is_still_405(tmp_path: Path) -> None:
    app = create_app(
        Repos(), token="tok", static_dir=None, origins=set(), served=Served(PUBLIC, PROXY)
    )
    r = TestClient(app, base_url=PUBLIC).post(
        "/api/repos", headers=WRITE, json={"source": "other/notes"}
    )
    assert r.status_code == 405 and r.json()["error"]["code"] == "open_disabled"
    assert not (tmp_path / "cache").exists()


def test_served_info_offers_github_with_the_configured_limits(
    tmp_path: Path, remote: object
) -> None:
    config = OpenConfig(
        enabled=True, clone_timeout_s=60, max_clone_mb=50, max_repos=5, opens_per_ip_per_hour=3
    )
    site = Site(tmp_path, open_config=config)
    assert site.client.get("/api/info", headers=READ).json() == {
        "mode": "served",
        "can_open": True,
        "open_kinds": ["github"],
        "limits": {
            "clone_timeout_s": 60,
            "max_clone_mb": 50,
            "max_repos": 5,
            "opens_per_ip_per_hour": 3,
        },
        "assist": None,  # P9: no [assist] (design §20.4)
    }


def test_reopening_a_visitor_repo_fetches_it_when_older_than_ten_minutes(
    tmp_path: Path, remote: object
) -> None:
    builder = public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path)
    first = site.open("other/notes").json()["sha"]
    bare = tmp_path / "remotes" / "other" / "notes.git"
    second = advance(builder, bare, "Hello {{ who }}\n")
    assert site.open("other/notes").json()["sha"] == first  # fresh: no fetch
    age(clone_dir(tmp_path, "other", "notes"), 11 * 60)
    assert site.open("other/notes").json()["sha"] == second


# --- no credentials ------------------------------------------------------------------------


def test_a_missing_repo_is_404_and_the_clone_carried_no_credential(
    tmp_path: Path, remote: object
) -> None:
    exe, log = env_git(tmp_path)
    site = Site(tmp_path, git=exe, token=SECRET)
    r = site.open("other/private")
    assert r.status_code == 404
    assert r.json() == {"error": {"code": "repo_unavailable", "message": UNAVAILABLE}}
    [call] = clone_calls(log, "other/private")
    assert SECRET not in call and "LITE_PROMPT_GITHUB_TOKEN" not in call
    assert "credential.helper" not in call.splitlines()[0]  # nothing in argv
    env = dict(line.split("=", 1) for line in call.splitlines()[1:] if "=" in line)
    for key, value in ANONYMOUS_ENV.items():
        assert env.get(key, "") == value, key
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    parent = clone_dir(tmp_path, "other", "private").parent
    assert [p.name for p in parent.iterdir()] == [".private.lock"]  # no clone, no partial


def test_a_pinned_clone_still_gets_the_token(tmp_path: Path, remote: object) -> None:
    """The control for the test above: the owner's configured repo is cloned with the helper."""
    exe, log = env_git(tmp_path)
    Repos(git_executable=exe, github=settings_for(tmp_path, token=SECRET)).open_github(PINNED)
    [call] = clone_calls(log, "owner/lite-rag")
    assert f"LITE_PROMPT_GITHUB_TOKEN={SECRET}" in call


def test_an_unreadable_remote_is_404(tmp_path: Path, remote: object) -> None:
    public_repo(tmp_path, "other", "locked")
    bare = tmp_path / "remotes" / "other" / "locked.git"
    bare.chmod(0)
    try:
        r = Site(tmp_path).open("other/locked")
    finally:
        bare.chmod(0o755)
    assert r.status_code == 404 and r.json()["error"]["code"] == "repo_unavailable"


def test_githubs_answer_for_a_private_repo_is_404_without_gits_words(
    tmp_path: Path, remote: object
) -> None:
    """What git prints for a private GitHub repo without credentials, mapped; never echoed."""
    stderr = "fatal: could not read Username for 'https://github.com': terminal prompts disabled"
    exe = fake_git(
        tmp_path,
        "privategit",
        f'case "$*" in *" clone "*other/secret*) echo "{stderr}" >&2; exit 128;; esac\n'
        'exec git "$@"',
    )
    r = Site(tmp_path, git=exe).open("other/secret")
    assert r.status_code == 404
    assert r.json()["error"]["message"] == UNAVAILABLE
    assert "Username" not in r.text and "secret" not in r.text


def test_the_visitor_environment_reaches_no_credential_helper_or_askpass(
    tmp_path: Path, git_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real git asked for github.com credentials: with a helper in the global config, an
    askpass program and the token in lite-prompt's environment, the visitor's environment gets
    none of them (and so fails); the owner's environment does (the control). Neither the system
    nor the global config is read at all (an extra header in each)."""
    called = tmp_path / "called.log"
    helper = f'!f() {{ echo helper >> "{called}"; echo username=u; echo password=LEAKED; }}; f'
    (git_env / ".gitconfig").write_text(
        f'[credential]\n\thelper = "{helper}"\n[http]\n\textraHeader = "X-Leak: global"\n'
    )
    system = tmp_path / "system.gitconfig"
    system.write_text('[http]\n\textraHeader = "X-Leak: system"\n')
    monkeypatch.delenv("GIT_CONFIG_NOSYSTEM")
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", str(system))
    askpass = fake_git(tmp_path, "askpass", f'echo askpass >> "{called}"; echo LEAKED')
    monkeypatch.setenv("GIT_ASKPASS", askpass)
    monkeypatch.setenv("LITE_PROMPT_GITHUB_TOKEN", SECRET)
    query = "protocol=https\nhost=github.com\n\n"
    headers = ("config", "--get-all", "http.extraHeader")
    owner = GitHubSettings(cache_dir=tmp_path, token="")
    owner_git = Git(tmp_path, env=owner.env())
    assert owner_git.run(*headers).split("\n")[:2] == ["X-Leak: system", "X-Leak: global"]
    assert "LEAKED" in owner_git.run("credential", "fill", stdin=query)
    assert called.read_text().split() == ["helper"]
    called.unlink()
    (git_env / ".gitconfig").write_text('[http]\n\textraHeader = "X-Leak: global"\n')
    assert "LEAKED" in owner_git.run("credential", "fill", stdin=query)  # no helper: askpass
    assert set(called.read_text().split()) == {"askpass"}  # asked for username and password
    called.unlink()
    (git_env / ".gitconfig").write_text(
        f'[credential]\n\thelper = "{helper}"\n[http]\n\textraHeader = "X-Leak: global"\n'
    )
    visitor = Git(tmp_path, env=owner.public().env())
    with pytest.raises(GitError):  # exit 1: no value
        visitor.run(*headers)
    with pytest.raises(GitError) as info:
        visitor.run("credential", "fill", stdin=query)
    assert "terminal prompts disabled" in info.value.stderr
    assert not called.exists()
    assert owner.public().env()["HOME"] == os.devnull  # no ~/.netrc for git's HTTP transport


def test_a_visitor_repo_is_read_and_refreshed_without_the_token(
    tmp_path: Path, remote: object
) -> None:
    builder = public_repo(tmp_path, "other", "notes")
    exe, log = env_git(tmp_path)
    site = Site(tmp_path, git=exe, token=SECRET)
    body = site.open("other/notes").json()
    bare = tmp_path / "remotes" / "other" / "notes.git"
    advance(builder, bare, "Hello {{ who }}\n")
    age(clone_dir(tmp_path, "other", "notes"), 61)
    log.write_text("")
    r = site.client.post(f"/api/repos/{body['repo_id']}/refresh", headers=WRITE)
    assert r.status_code == 200 and r.json()["sha"] != body["sha"]
    content = site.client.get(
        f"/api/repos/{body['repo_id']}/content",
        headers=READ,
        params={"at": r.json()["sha"], "path": "prompts/a.j2", "rev": r.json()["sha"]},
    )
    assert content.json()["text"] == "Hello {{ who }}\n"  # a blob fetched on demand
    text = log.read_text()
    assert " fetch " in text and "cat-file" in text
    assert SECRET not in text and "LITE_PROMPT_GITHUB_TOKEN" not in text


# --- size and time -------------------------------------------------------------------------


def big_remote(tmp_path: Path, owner: str, repo: str, entries: int = 60_000) -> None:
    """A repo whose one tree lists `entries` empty files with random names: about 1.4 MB as a
    blobless clone (measured), so over a 1 MB limit."""
    builder = RepoBuilder(tmp_path / "src" / owner / repo)
    empty = builder.git("hash-object", "-w", "--stdin").strip()
    lines = "".join(f"100644 {empty}\t{secrets.token_hex(20)}\n" for _ in range(entries))
    subprocess.run(
        ["git", "update-index", "--index-info"],
        input=lines,
        cwd=builder.root,
        check=True,
        text=True,
    )
    builder.git("commit", "-q", "-m", "many files")
    bare_remote(tmp_path / "remotes", owner, repo, builder)


def test_a_clone_over_the_size_limit_is_413_and_removed(tmp_path: Path, remote: object) -> None:
    big_remote(tmp_path, "other", "huge")
    public_repo(tmp_path, "other", "small")
    site = Site(tmp_path, open_config=OpenConfig(enabled=True, max_clone_mb=1))
    r = site.open("other/huge")
    assert r.status_code == 413
    assert r.json()["error"] == {
        "code": "repo_too_large",
        "message": "this repository is over the 1 MB limit for repositories opened here",
    }
    parent = clone_dir(tmp_path, "other", "huge").parent
    assert sorted(p.name for p in parent.iterdir()) == [".huge.lock"]
    assert site.listed() == [("github.com/owner/lite-rag", True)]
    assert site.open("other/small").status_code == 200  # a small one fits


def test_a_clone_over_the_time_limit_is_504_and_removed(tmp_path: Path, remote: object) -> None:
    """git and what it started are stopped: a child that would write into the clone's directory
    after the timeout never does."""
    public_repo(tmp_path, "other", "slow")
    exe = fake_git(
        tmp_path,
        "slowgit",
        'case "$*" in *" clone "*other/slow*)\n'
        '  for last in "$@"; do :; done\n'
        '  (sleep 1.5; mkdir -p "$last"; touch "$last/late") &\n'
        '  git "$@"; wait; exit 0;;\n'
        "esac\n"
        'exec git "$@"',
    )
    config = OpenConfig.model_construct(enabled=True, clone_timeout_s=1)
    site = Site(tmp_path, git=exe, open_config=config)
    started = time.monotonic()
    r = site.open("other/slow")
    assert time.monotonic() - started < 1.4
    assert r.status_code == 504
    assert r.json()["error"] == {
        "code": "git_timeout",
        "message": "the clone took longer than 1 s and was stopped",
    }
    time.sleep(1.0)  # past the moment the stopped child would have written
    parent = clone_dir(tmp_path, "other", "slow").parent
    assert sorted(p.name for p in parent.iterdir()) == [".slow.lock"]


def test_a_clone_is_stopped_as_soon_as_it_passes_the_size_limit(
    tmp_path: Path, remote: object
) -> None:
    """Codex P8 (High): the size is watched while git writes, not only measured afterwards, so
    a huge repo cannot fill the disk before the check."""
    public_repo(tmp_path, "other", "growing")
    exe = fake_git(
        tmp_path,
        "growgit",
        'case "$*" in *" clone "*other/growing*)\n'
        '  for last in "$@"; do :; done\n'
        '  git "$@"; dd if=/dev/zero of="$last/.git/filler" bs=1024 count=2048 2>/dev/null\n'
        "  sleep 30; exit 0;;\n"
        "esac\n"
        'exec git "$@"',
    )
    config = OpenConfig.model_construct(enabled=True, clone_timeout_s=20, max_clone_mb=1)
    site = Site(tmp_path, git=exe, open_config=config)
    started = time.monotonic()
    r = site.open("other/growing")
    assert time.monotonic() - started < 5
    assert (r.status_code, r.json()["error"]["code"]) == (413, "repo_too_large")
    parent = clone_dir(tmp_path, "other", "growing").parent
    assert sorted(p.name for p in parent.iterdir()) == [".growing.lock"]


# --- one clone at a time -------------------------------------------------------------------


def gated_git(tmp_path: Path) -> tuple[str, Path]:
    """A git whose clone of other/slow waits for tmp_path/release (and says it started in
    tmp_path/started); every call's argv is logged."""
    log = tmp_path / "gated.log"
    log.touch()
    body = (
        f'echo "$*" >> "{log}"\n'
        'case "$*" in *" clone "*other/slow*)\n'
        f'  touch "{tmp_path}/started"\n'
        f'  i=0; while [ ! -e "{tmp_path}/release" ] && [ $i -lt 200 ]; do\n'
        "    sleep 0.05; i=$((i+1)); done;;\n"
        "esac\n"
        'exec git "$@"'
    )
    return fake_git(tmp_path, "gatedgit", body), log


def wait_for(path: Path) -> None:
    deadline = time.monotonic() + 10
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.02)


def test_one_clone_at_a_time_another_repo_is_busy_the_same_one_waits(
    tmp_path: Path, remote: object
) -> None:
    for name in ("slow", "fast", "known"):
        public_repo(tmp_path, "other", name)
    exe, log = gated_git(tmp_path)
    site = Site(tmp_path, git=exe)
    known = site.open("other/known").json()
    results: dict[str, Any] = {}

    def open_slow(key: str) -> None:
        results[key] = site.visitors.open("other/slow", None, f"198.51.100.{len(key)}")

    first = threading.Thread(target=open_slow, args=("a",))
    first.start()
    wait_for(tmp_path / "started")
    busy = site.open("other/fast")
    assert busy.status_code == 429
    assert busy.json()["error"]["code"] == "busy"
    again = site.open("other/known")  # open already: shown as cached, no clone needed
    assert (again.status_code, again.json()["sha"]) == (200, known["sha"])
    second = threading.Thread(target=open_slow, args=("bb",))
    second.start()
    time.sleep(0.2)
    assert second.is_alive()  # waits for the clone of the same repo
    (tmp_path / "release").touch()
    first.join(10)
    second.join(10)
    assert results["a"].repo_id == results["bb"].repo_id
    assert (
        sum(" clone " in f" {c} " and "other/slow" in c for c in log.read_text().splitlines()) == 1
    )
    assert site.open("other/fast").status_code == 200  # the slot is free again


def test_only_a_few_opens_wait_for_a_running_clone(tmp_path: Path, remote: object) -> None:
    """Codex P8 (Medium): each waiter holds a server thread, so their number is bounded."""
    public_repo(tmp_path, "other", "slow")
    exe, _ = gated_git(tmp_path)
    site = Site(tmp_path, git=exe)
    waiters = [
        threading.Thread(target=site.visitors.open, args=("other/slow", None, f"198.51.100.{i}"))
        for i in range(1 + MAX_WAITERS)
    ]
    waiters[0].start()
    wait_for(tmp_path / "started")
    for t in waiters[1:]:
        t.start()
    deadline = time.monotonic() + 5
    while site.visitors.waiting < MAX_WAITERS:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    one_more = site.open("other/slow")
    assert (one_more.status_code, one_more.json()["error"]["code"]) == (429, "busy")
    (tmp_path / "release").touch()
    for t in waiters:
        t.join(10)
    assert site.open("other/slow").status_code == 200


# --- per-client limit ----------------------------------------------------------------------


def test_opens_per_client_are_limited_per_hour_then_allowed_again(
    tmp_path: Path, remote: object
) -> None:
    public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path, open_config=OpenConfig(enabled=True, opens_per_ip_per_hour=2))
    assert site.open("other/notes", ip="203.0.113.7").status_code == 200
    site.clock.now += 1000
    assert site.open("owner/lite-rag", ip="203.0.113.7").status_code == 200  # counts too
    limited = site.open("other/notes", ip="203.0.113.7")
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limited"
    assert site.open("other/notes", ip="203.0.113.8").status_code == 200  # another client
    site.clock.now += 2600  # the first open is an hour old: one slot again
    assert site.open("other/notes", ip="203.0.113.7").status_code == 200
    assert site.open("other/notes", ip="203.0.113.7").status_code == 429
    site.clock.now += 1001
    assert site.open("other/notes", ip="203.0.113.7").status_code == 200


def test_the_client_is_the_last_forwarded_address(tmp_path: Path, remote: object) -> None:
    """Caddy appends the address it saw; what a client puts before it is not trusted."""
    public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path, open_config=OpenConfig(enabled=True, opens_per_ip_per_hour=1))
    assert site.open("other/notes", ip="10.0.0.1, 203.0.113.7").status_code == 200
    assert site.open("other/notes", ip="10.0.0.2, 203.0.113.7").status_code == 429
    assert site.open("other/notes", ip="203.0.113.7, 203.0.113.9").status_code == 200


def test_local_mode_has_no_limits_and_ignores_forwarded_addresses(
    tmp_path: Path, remote: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITE_PROMPT_GITHUB_BASE", f"file://{tmp_path / 'remotes'}")
    monkeypatch.setenv("LITE_PROMPT_CACHE_DIR", str(tmp_path / "cache"))
    client = client_for(Repos())
    headers = {"origin": BASE, "x-lite-prompt-token": "tok", "x-forwarded-for": "203.0.113.7"}
    for _ in range(OpenConfig().opens_per_ip_per_hour + 2):
        r = client.post("/api/repos", headers=headers, json={"source": PINNED})
        assert (r.status_code, r.json()["pinned"]) == (200, True)


# --- the visitor list and removal ----------------------------------------------------------


def test_the_least_recently_opened_visitor_repo_is_removed_never_pinned_or_held(
    tmp_path: Path, remote: object
) -> None:
    for name in ("a", "b", "c", "d"):
        public_repo(tmp_path, "other", name)
    site = Site(tmp_path, open_config=OpenConfig(enabled=True, max_repos=2))
    opened = {}
    for name in ("a", "b"):
        site.clock.now += 10
        opened[name] = site.open(f"other/{name}").json()
    a = opened["a"]
    with site.repos.reading(a["repo_id"], a["sha"]):  # a request reading a right now
        site.clock.now += 10
        assert site.open("other/c").status_code == 200
    # a is the oldest but in use: b went instead; the pinned repo is never a candidate
    assert site.listed() == [
        ("github.com/owner/lite-rag", True),
        ("github.com/other/c", False),
        ("github.com/other/a", False),
    ]
    assert not clone_dir(tmp_path, "other", "b").exists()
    site.clock.now += 10
    assert site.open("other/d").status_code == 200
    assert [s for s, _ in site.listed()] == [
        "github.com/owner/lite-rag",
        "github.com/other/d",
        "github.com/other/c",
    ]
    assert not clone_dir(tmp_path, "other", "a").exists()
    assert (clone_dir(tmp_path) / ".git").is_dir()  # the pinned clone
    # a removed repo's snapshots stop resolving, cleanly
    for path, params in (("", {}), ("/prompts", {"at": a["sha"]})):
        r = site.client.get(f"/api/repos/{a['repo_id']}{path}", headers=READ, params=params)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found")


def test_the_list_shows_the_ten_most_recently_opened_visitor_repos(
    tmp_path: Path, remote: object
) -> None:
    names = [f"r{i:02d}" for i in range(RECENT_VISITORS + 2)]
    for name in names:
        public_repo(tmp_path, "other", name)
    site = Site(tmp_path)
    for i, name in enumerate(names):
        site.clock.now += 1
        assert site.open(f"other/{name}", ip=f"198.51.100.{i}").status_code == 200
    expected = [f"github.com/other/{n}" for n in reversed(names)][:RECENT_VISITORS]
    assert site.listed() == [("github.com/owner/lite-rag", True)] + [(s, False) for s in expected]


def test_the_visitor_list_survives_a_restart_without_network_and_drops_missing_clones(
    tmp_path: Path, remote: object
) -> None:
    for name in ("a", "b", "c"):
        public_repo(tmp_path, "other", name)
    site = Site(tmp_path)
    for name in ("a", "b", "c"):
        site.clock.now += 60
        site.open(f"other/{name}", ref="main" if name == "b" else "HEAD")
    saved = json.loads((tmp_path / "cache" / "visitors.json").read_text())
    assert [(e["source"], e["ref"]) for e in saved] == [
        ("other/c", "HEAD"),
        ("other/b", "main"),
        ("other/a", "HEAD"),
    ]
    assert saved[0]["last_opened"] == site.clock.now
    shutil.rmtree(clone_dir(tmp_path, "other", "c"))

    exe, log = env_git(tmp_path)
    restarted = Site(tmp_path, git=exe)
    restored = restarted.visitors.restore()
    assert restored == 2
    assert restarted.listed() == [
        ("github.com/owner/lite-rag", True),
        ("github.com/other/b", False),
        ("github.com/other/a", False),
    ]
    assert (
        restarted.client.get(
            f"/api/repos/{repo_id_for('github.com/other/b')}", headers=READ
        ).json()["ref"]
        == "main"
    )
    calls = [line for line in log.read_text().splitlines() if line.startswith("ARGV ")]
    assert not any(" clone " in c or " fetch " in c for c in calls)
    again = json.loads((tmp_path / "cache" / "visitors.json").read_text())
    assert [e["source"] for e in again] == ["other/b", "other/a"]


def test_a_clone_whose_ref_does_not_resolve_is_removed(tmp_path: Path, remote: object) -> None:
    """Otherwise it would stay on disk unregistered, never removed: `max_repos` bypassed."""
    public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path)
    r = site.open("other/notes", ref="nope")
    assert r.status_code == 400 and "nope" in r.json()["error"]["message"]
    assert not clone_dir(tmp_path, "other", "notes").exists()
    assert site.open("other/notes").status_code == 200  # and it opens fine with a good ref


def test_restore_ignores_entries_with_a_timestamp_that_is_not_a_number(
    tmp_path: Path, remote: object
) -> None:
    """Codex P8 (Low): NaN would make the least-recently-opened order meaningless."""
    public_repo(tmp_path, "other", "notes")
    Site(tmp_path).open("other/notes")
    saved = tmp_path / "cache" / "visitors.json"
    entry = json.loads(saved.read_text())[0]
    bad = [{**entry, "last_opened": float("nan")}, {**entry, "last_opened": float("inf")}]
    saved.write_text(json.dumps([*bad, entry]))  # NaN / Infinity: what json.loads accepts
    restarted = Site(tmp_path)
    assert restarted.visitors.restore() == 1
    assert json.loads(saved.read_text()) == [entry]


def test_a_restored_entry_whose_ref_is_gone_is_dropped_and_removed(
    tmp_path: Path, remote: object
) -> None:
    builder = public_repo(tmp_path, "other", "notes")
    builder.branch("dev")
    advance(builder, tmp_path / "remotes" / "other" / "notes.git", "dev\n", branch="dev")
    site = Site(tmp_path)
    assert site.open("other/notes", ref="dev").status_code == 200
    clone = clone_dir(tmp_path, "other", "notes")
    subprocess.run(
        ["git", "update-ref", "-d", "refs/remotes/origin/dev"], cwd=clone, check=True, timeout=30
    )
    restarted = Site(tmp_path)
    assert restarted.visitors.restore() == 0
    assert not clone.exists()
    assert json.loads((tmp_path / "cache" / "visitors.json").read_text()) == []


# --- no model review, no timed refresh -----------------------------------------------------


class RecordingHistory(History):
    """The real history, recording which repos the review pass asked to review."""

    def __init__(self) -> None:
        super().__init__(FakeCounter(), scanner=FakeScanner())
        self.asked: list[str] = []

    def request_reviews(self, snapshot: Snapshot) -> None:
        self.asked.append(snapshot.repo_id)
        super().request_reviews(snapshot)


def test_the_review_pass_covers_pinned_repos_only(tmp_path: Path, remote: object) -> None:
    public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path)
    site.open("other/notes")
    history = RecordingHistory()
    review_pass(site.repos, history)
    assert history.asked == [site.pinned]


def test_the_timed_refresh_fetches_pinned_repos_only(
    tmp_path: Path, remote: tuple[RepoBuilder, Path]
) -> None:
    pinned_builder, pinned_bare = remote
    builder = public_repo(tmp_path, "other", "notes")
    site = Site(tmp_path)
    visitor = site.open("other/notes").json()
    pinned_new = advance(pinned_builder, pinned_bare, "Pinned v2\n")
    advance(builder, tmp_path / "remotes" / "other" / "notes.git", "Visitor v2\n")
    age(clone_dir(tmp_path), 3600)
    age(clone_dir(tmp_path, "other", "notes"), 3600)
    TimedRefresh(site.repos, every=600).tick()
    assert site.repos.get(site.pinned).sha == pinned_new
    assert site.repos.get(visitor["repo_id"]).sha == visitor["sha"]  # not fetched


# --- Codex P8 final review ------------------------------------------------------------------------


def test_a_tree_too_large_to_list_is_refused_before_it_is_held_in_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Codex P8 (High): `ls-tree` output is read up to a cap; a bigger tree is a bounded error,
    not a list of every entry in memory."""
    import lite_prompt.git as git_module
    from lite_prompt.errors import RepoTooLarge

    b = RepoBuilder(tmp_path / "r")
    for n in range(200):
        b.write(f"src/f{n:03}.py", "x = 1\n")
    sha = b.commit("many")
    git = Git(b.root)
    assert len(git.ls_tree(sha)) == 200
    monkeypatch.setattr(git_module, "MAX_TREE_BYTES", 2_000)
    with pytest.raises(RepoTooLarge, match="too many files"):
        git.ls_tree(sha)


def test_a_visitor_repo_that_grew_past_the_limit_is_removed_when_fetched_again(
    tmp_path: Path, remote: object
) -> None:
    """Codex P8 (Medium): the size limit holds for the fetch of a stale visitor clone too."""
    public_repo(tmp_path, "other", "grows")
    exe = fake_git(
        tmp_path,
        "fetchgrow",
        'case "$*" in *" fetch "*)\n'
        '  git "$@"; dd if=/dev/zero of=.git/filler bs=1024 count=2048 2>/dev/null; exit 0;;\n'
        "esac\n"
        'exec git "$@"',
    )
    config = OpenConfig.model_construct(enabled=True, clone_timeout_s=20, max_clone_mb=1)
    site = Site(tmp_path, git=exe, open_config=config)
    assert site.open("other/grows").status_code == 200
    clone = clone_dir(tmp_path, "other", "grows")
    age(clone, 3600)
    r = site.open("other/grows")
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "repo_too_large"
    assert not clone.exists()
    assert ("github.com/other/grows", False) not in site.listed()


def test_the_rate_limiter_remembers_a_bounded_number_of_addresses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Codex P8 (Low): many distinct addresses inside one hour cannot grow the table forever."""
    import lite_prompt.visitors as visitors_module
    from lite_prompt.visitors import RateLimiter

    monkeypatch.setattr(visitors_module, "MAX_CLIENTS", 50)
    limiter = RateLimiter(limit=10, message="too many", clock=lambda: 1000.0)
    for n in range(500):
        limiter.hit(f"198.51.100.{n}")
    assert len(limiter._hits) <= 50


def test_the_rate_limiter_says_when_a_key_is_full_and_raises_the_callers_error() -> None:
    """P9: the assistant's limiters answer 429 `assist_quota`, and its wrong-code lockout asks
    whether an address is full before it compares a code (design §20.4)."""
    from lite_prompt.errors import AssistQuota, RateLimited
    from lite_prompt.visitors import RateLimiter

    now = [1000.0]
    limiter = RateLimiter(2, 60.0, message="two a minute", clock=lambda: now[0], error=AssistQuota)
    assert not limiter.full("a")
    limiter.hit("a")
    assert not limiter.full("a")
    limiter.hit("a")
    assert limiter.full("a") and not limiter.full("b")
    with pytest.raises(AssistQuota, match="two a minute") as err:
        limiter.hit("a")
    assert (err.value.status, err.value.code) == (429, "assist_quota")
    assert limiter.full("a")  # a refused hit is not counted, and `full` counts nothing
    now[0] += 60.5
    assert not limiter.full("a")
    plain = RateLimiter(1, message="one", clock=lambda: now[0])
    plain.hit("a")
    with pytest.raises(RateLimited):  # the default error is unchanged
        plain.hit("a")


# --- security review of the P8 commit -------------------------------------------------------------


def test_a_visitor_never_sees_a_cached_clone_the_remote_no_longer_serves(
    tmp_path: Path, remote: object
) -> None:
    """Security review P8 (High): a clone in the cache (made with credentials, or of a repo since
    made private or deleted) is not shown when the anonymous fetch is refused: 404 and removed."""
    public_repo(tmp_path, "other", "gone")
    site = Site(tmp_path)
    assert site.open("other/gone").status_code == 200
    clone = clone_dir(tmp_path, "other", "gone")
    shutil.rmtree(tmp_path / "remotes" / "other" / "gone.git")  # now private, or deleted
    age(clone, 3600)
    r = site.open("other/gone")
    assert (r.status_code, r.json()["error"]["code"]) == (404, "repo_unavailable")
    assert not clone.exists()
    assert ("github.com/other/gone", False) not in site.listed()


def test_refreshing_a_visitor_repo_keeps_its_size_limit(tmp_path: Path, remote: object) -> None:
    """Security review P8 (Medium): the page's refresh of a visitor repo is size-capped as its
    open is; over the limit the repo is removed."""
    public_repo(tmp_path, "other", "grows")
    exe = fake_git(
        tmp_path,
        "fetchgrow",
        'case "$*" in *" fetch "*)\n'
        '  git "$@"; dd if=/dev/zero of=.git/filler bs=1024 count=2048 2>/dev/null; exit 0;;\n'
        "esac\n"
        'exec git "$@"',
    )
    config = OpenConfig.model_construct(enabled=True, clone_timeout_s=20, max_clone_mb=1)
    site = Site(tmp_path, git=exe, open_config=config)
    repo_id = site.open("other/grows").json()["repo_id"]
    clone = clone_dir(tmp_path, "other", "grows")
    age(clone, 3600)
    r = site.client.post(f"/api/repos/{repo_id}/refresh", headers=WRITE)
    assert (r.status_code, r.json()["error"]["code"]) == (413, "repo_too_large")
    assert not clone.exists()


def test_an_unregistered_clone_is_checked_anonymously_however_fresh(
    tmp_path: Path, remote: object
) -> None:
    """Security review P8 (follow-up): a clone on disk that is not a registered visitor repo (left
    by a credentialed run, or a removed config entry) is fetched anonymously before a visitor
    sees it, even when it is younger than 10 minutes."""
    public_repo(tmp_path, "other", "left")
    first = Site(tmp_path)
    assert first.open("other/left").status_code == 200
    clone = clone_dir(tmp_path, "other", "left")
    (tmp_path / "cache" / "visitors.json").unlink()  # the next run does not know this clone
    shutil.rmtree(tmp_path / "remotes" / "other" / "left.git")  # now private, or deleted
    r = Site(tmp_path).open("other/left")  # fresh: fetched a moment ago
    assert (r.status_code, r.json()["error"]["code"]) == (404, "repo_unavailable")
    assert not clone.exists()
