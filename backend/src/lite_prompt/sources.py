"""Opened repositories (design §5, §6): local paths and GitHub sources (cache clones, P4), and
the repos a visitor opened in served mode (design §19): unpinned, reached without credentials,
and removable while nothing uses them."""

import hashlib
import logging
import threading
from collections import Counter, OrderedDict
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from lite_prompt import github
from lite_prompt.contracts import RepoDetail, RepoSummary
from lite_prompt.errors import (
    FetchFailed,
    GitError,
    GitTimeout,
    LitePromptError,
    NotFound,
    RepoTooLarge,
    RepoUnavailable,
    SourceError,
)
from lite_prompt.git import Git
from lite_prompt.github import GitHubSettings, GitHubSource

log = logging.getLogger("lite_prompt.sources")

STALE_ON_OPEN = 10 * 60  # seconds: opening a cache clone older than this fetches first (§6)
REFRESH_EVERY = 60  # seconds: at most one fetch per repo per minute (§17.3)

MAX_SNAPSHOTS = 64  # resolved snapshot shas remembered per repo, most recent kept
RECENT_VISITORS = 10  # visitor repos `list` shows, most recently opened first (design §19.1)
UNAVAILABLE = "not found, or private: only public repositories can be opened here"


def repo_id_for(canonical_source: str) -> str:
    return hashlib.sha256(canonical_source.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Snapshot:
    """A snapshot this process resolved (design §5): what history requests read at."""

    repo_id: str
    root: Path
    sha: str
    git: Git
    worktree: bool  # the source has a working copy (local); GitHub cache clones do not
    rules: Mapping[str, object] = field(default_factory=dict)  # command-line discovery overrides


@dataclass(frozen=True)
class _Opened:
    repo_id: str
    root: Path
    ref: str
    remote: GitHubSource | None = None  # set for a GitHub source; root is then its cache clone
    # False: a visitor opened it in served mode (design §19): no credentials, no model review,
    # no timed refresh, removable
    pinned: bool = True
    opened_at: float = 0.0  # wall clock of a visitor's last open

    @property
    def source(self) -> str:
        return self.remote.canonical if self.remote else str(self.root)

    @property
    def name(self) -> str:
        return self.remote.repo if self.remote else self.root.name

    def rev(self, ref: str) -> str:
        """What `ref` resolves as: a cache clone is never checked out, so its refs are the
        remote-tracking ones."""
        return ref if self.remote is None else f"refs/remotes/origin/{ref}"


class Repos:
    """The repositories opened in this process, by id; the ref is resolved on every `get`."""

    def __init__(
        self,
        *,
        git_executable: str = "git",
        github: GitHubSettings | None = None,
        rule_overrides: Mapping[str, object] | None = None,
    ) -> None:
        """`rule_overrides`: discovery keys from the command line (design §7), applied to local
        repos only."""
        self._git_executable = git_executable
        self._rule_overrides = dict(rule_overrides or {})
        self._github = github
        self._opened: dict[str, _Opened] = {}
        self._snapshots: dict[str, OrderedDict[str, None]] = {}
        # guards the registrations, the snapshots and the holds; never held across a git call
        self._lock = threading.Lock()
        # requests and opens using a repo right now; a visitor repo is removed only at zero
        self._holds: Counter[str] = Counter()
        # the size limit of a visitor repo's fetches (design §19.2), set by Visitors in served mode
        self.visitor_max_bytes: int | None = None
        self._removing: set[str] = set()  # unregistered, its directory being deleted

    @property
    def github_settings(self) -> GitHubSettings:
        if self._github is None:
            self._github = GitHubSettings.from_env()
        return self._github

    def _git(self, cwd: Path) -> Git:
        return Git(cwd, executable=self._git_executable)

    def _remember(self, repo_id: str, sha: str) -> None:
        with self._lock:
            shas = self._snapshots.setdefault(repo_id, OrderedDict())
            shas[sha] = None
            shas.move_to_end(sha)
            while len(shas) > MAX_SNAPSHOTS:
                shas.popitem(last=False)

    @contextmanager
    def _hold(self, repo_id: str, *, registered: bool = True) -> Iterator[_Opened | None]:
        """Keeps a repo from being removed while the block runs (design §19.2): taken under the
        same lock as the lookup, so a removal either happened before (NotFound) or skips it.
        `registered=False`: an open that may register the repo; yields its registration, if
        any."""
        with self._lock:
            opened = self._opened.get(repo_id)
            if repo_id in self._removing or (registered and opened is None):
                raise NotFound(f"no open repository {repo_id}")
            self._holds[repo_id] += 1
        try:
            yield opened
        finally:
            with self._lock:
                self._holds[repo_id] -= 1
                if not self._holds[repo_id]:
                    del self._holds[repo_id]

    @contextmanager
    def reading(self, repo_id: str, at: str) -> Iterator[Snapshot]:
        """`snapshot(repo_id, at)`, held while the block reads it."""
        with self._hold(repo_id):
            yield self.snapshot(repo_id, at)

    def snapshot(self, repo_id: str, at: str) -> Snapshot:
        """The snapshot `at` of an open repo; NotFound unless this process resolved that sha for
        it (design §12) — so `at` can never name a ref, an option or another commit. No git call.
        A GitHub cache clone has no working copy (design §8.4) and reads through the git runner
        that carries its transport and credential settings."""
        with self._lock:
            opened = self._opened.get(repo_id)
            known = at in self._snapshots.get(repo_id, ())
        if opened is None:
            raise NotFound(f"no open repository {repo_id}")
        if not known:
            raise NotFound(f"{at!r} is not a snapshot of this repository; reload the page")
        local = opened.remote is None
        return Snapshot(
            repo_id,
            opened.root,
            at,
            self._git_for(opened),
            worktree=local,
            rules=self._rule_overrides if local else {},
        )

    def _settings(self, opened: _Opened) -> GitHubSettings:
        """A visitor's repo is reached without any credential (design §19.2), reads included."""
        return self.github_settings if opened.pinned else self.github_settings.public()

    def _git_for(self, opened: _Opened) -> Git:
        if opened.remote is None:
            return self._git(opened.root)
        return Git(
            opened.root,
            executable=self._git_executable,
            env=self._settings(opened).env(),
            promisor=True,
        )

    def git(self, repo_id: str) -> Git:
        """The git runner for an opened repo: in a cache clone it carries the transports and
        credentials a partial clone needs to fetch blobs on demand."""
        return self._git_for(self._get(repo_id))

    def open_source(self, text: str, ref: str | None = None) -> RepoDetail:
        """A source as typed (design §6): an existing local path wins; else a GitHub source;
        else the local path's own error."""
        if not Path(text).expanduser().exists() and github.looks_like_github(text):
            return self.open_github(text, ref)
        return self.open_local(Path(text), ref or "HEAD")

    def open_local(self, path: Path, ref: str = "HEAD") -> RepoDetail:
        path = path.expanduser()
        if not path.is_dir():
            raise SourceError(f"{path} does not exist or is not a directory")
        try:
            top = self._git(path).run("rev-parse", "--show-toplevel")
        except GitError as exc:
            # git works (ensure_git ran); any refusal here is about this directory: not a repo,
            # a bare repo, a safe.directory ownership check, a broken .git file
            raise SourceError(f"cannot open {path} as a git repository: {exc.public()}") from exc
        root = Path(top.strip()).resolve()
        return self._register(_Opened(repo_id_for(str(root)), root, ref))

    def open_github(self, text: str, ref: str | None = None) -> RepoDetail:
        """Clone into the cache on first open, fetch when the clone is older than 10 minutes
        (a failed fetch keeps the cached snapshot), then resolve the ref (design §6)."""
        source = github.parse_source(text)
        ref = github.check_ref(ref or "HEAD")
        settings = self.github_settings
        path = github.cache_path(settings, source)
        opened = _Opened(repo_id_for(source.canonical), path, ref, source)
        self._check_collision(opened)  # before any network traffic
        if not github.clone(settings, source, path, executable=self._git_executable):
            try:
                github.fetch(
                    settings, source, path, executable=self._git_executable, min_age=STALE_ON_OPEN
                )
            except (FetchFailed, GitTimeout) as exc:
                log.warning("showing the cached clone of %s: %s", source.canonical, exc.public())
        return self._register(opened)

    def open_visitor(
        self,
        source: GitHubSource,
        ref: str,
        *,
        now: float,
        timeout: float,
        max_bytes: int,
        network: bool = True,
    ) -> RepoDetail:
        """A repo a visitor opens in served mode (design §19.2), unpinned: cloned without any
        credential within `timeout` seconds and `max_bytes` on disk, or fetched when older than
        10 minutes; `network=False` (another clone runs) only re-registers an open one, as
        cached. A missing or private repo is RepoUnavailable, whatever git said. A clone not
        open before whose ref does not resolve is removed: unregistered, nothing would."""
        settings = self.github_settings.public()
        path = github.cache_path(settings, source)
        opened = _Opened(repo_id_for(source.canonical), path, ref, source, False, now)
        self._check_collision(opened)
        with self._hold(opened.repo_id, registered=not network) as known:
            if network:
                try:
                    # a clone not registered as a visitor repo may have been made with credentials:
                    # checked anonymously now, however fresh (security review P8)
                    stale = STALE_ON_OPEN if known is not None else 0.0
                    self._clone_or_fetch(settings, source, path, timeout, max_bytes, stale)
                except (RepoTooLarge, RepoUnavailable):
                    # grew past the limit (Codex P8), or refused to an anonymous fetch (security
                    # review P8): the clone goes, registered or only left on disk
                    if known is None or not known.pinned:
                        self._unregister(opened.repo_id)
                        github.remove_clone(path)
                    raise
            try:
                return self._register(opened)
            except LitePromptError:
                if known is None:
                    github.remove_clone(path)
                raise

    def _clone_or_fetch(
        self,
        settings: GitHubSettings,
        source: GitHubSource,
        path: Path,
        timeout: float,
        max_bytes: int,
        stale: float = STALE_ON_OPEN,
    ) -> None:
        """Clone anonymously, or fetch an existing clone older than `stale` seconds."""
        try:
            cloned = github.clone(
                settings,
                source,
                path,
                executable=self._git_executable,
                timeout=timeout,
                max_bytes=max_bytes,
            )
        except FetchFailed as exc:
            if exc.public() in (github.NO_ACCESS, github.AUTH_FAILED):
                raise RepoUnavailable(UNAVAILABLE) from None
            raise
        except GitTimeout:
            raise GitTimeout(f"the clone took longer than {timeout:g} s and was stopped") from None
        if cloned:
            return
        try:
            github.fetch(
                settings,
                source,
                path,
                executable=self._git_executable,
                min_age=stale,
                timeout=timeout,
                max_bytes=max_bytes,
            )
        except (FetchFailed, GitTimeout) as exc:
            if isinstance(exc, FetchFailed) and exc.public() in (
                github.NO_ACCESS,
                github.AUTH_FAILED,
            ):
                # anonymously refused: never show what the cache holds (security review P8)
                raise RepoUnavailable(UNAVAILABLE) from None
            log.warning("showing the cached clone of %s: %s", source.canonical, exc.public())

    def restore_visitor(self, source: GitHubSource, ref: str, opened_at: float) -> bool:
        """Re-register a visitor repo kept from an earlier run, without network (design §19.2);
        False when its clone is gone, its ref no longer resolves (the clone is then removed) or
        it is open already (a configured repo)."""
        path = github.cache_path(self.github_settings, source)
        opened = _Opened(repo_id_for(source.canonical), path, ref, source, False, opened_at)
        with self._lock:
            known = opened.repo_id in self._opened
        if known or not (path / ".git").is_dir():
            return False
        try:
            self._register(opened)
        except LitePromptError as exc:
            log.warning("dropped the visitor repo %s: %s", source.canonical, exc.public())
            github.remove_clone(path)
            return False
        return True

    def _unregister(self, repo_id: str) -> None:
        with self._lock:
            self._opened.pop(repo_id, None)
            self._snapshots.pop(repo_id, None)

    def remove_visitors(self, keep: int, protect: str | None = None) -> list[str]:
        """Remove the least recently opened visitor repos until at most `keep` are left: the
        registration first (its snapshots stop resolving), then the clone. Never a pinned repo,
        never one held (being opened, fetched or read), never `protect` (the repo just opened);
        returns the sources removed."""
        removed: list[str] = []
        while True:
            with self._lock:
                visitors = [o for o in self._opened.values() if not o.pinned]
                free = [o for o in visitors if not self._holds[o.repo_id] and o.repo_id != protect]
                if len(visitors) <= keep or not free:
                    return removed
                victim = min(free, key=lambda o: o.opened_at)
                del self._opened[victim.repo_id]
                self._snapshots.pop(victim.repo_id, None)
                self._removing.add(victim.repo_id)
            try:
                github.remove_clone(victim.root)
            finally:
                with self._lock:
                    self._removing.discard(victim.repo_id)
            log.info("removed the visitor repo %s", victim.source)
            removed.append(victim.source)

    def visitors(self) -> list[tuple[GitHubSource, str, float]]:
        """The visitor repos: (source, ref, last opened), most recently opened first."""
        with self._lock:
            entries = [o for o in self._opened.values() if not o.pinned]
        entries.sort(key=lambda o: o.opened_at, reverse=True)
        return [(o.remote, o.ref, o.opened_at) for o in entries if o.remote is not None]

    def is_pinned(self, repo_id: str) -> bool:
        with self._lock:
            opened = self._opened.get(repo_id)
        return opened is not None and opened.pinned

    def _check_collision(self, opened: _Opened) -> None:
        with self._lock:
            known = self._opened.get(opened.repo_id)
        if known is not None and known.source != opened.source:
            raise SourceError(
                f"repo id collision: {opened.source} and {known.source} share {opened.repo_id}"
            )

    def _register(self, opened: _Opened) -> RepoDetail:
        self._check_collision(opened)  # again for a GitHub source: cheap, a dict lookup
        detail = self._detail(opened)  # validates the ref before registering
        with self._lock:
            self._opened[opened.repo_id] = opened
        return detail

    def _get(self, repo_id: str) -> _Opened:
        with self._lock:
            opened = self._opened.get(repo_id)
        if opened is None:
            raise NotFound(f"no open repository {repo_id}")
        return opened

    def get(self, repo_id: str) -> RepoDetail:
        with self._hold(repo_id):
            return self._detail(self._get(repo_id))

    def refresh(self, repo_id: str) -> RepoDetail:
        """GitHub sources: fetch, at most once a minute per repo; both: re-resolve the ref."""
        with self._hold(repo_id):
            opened = self._get(repo_id)
            if opened.remote is not None:
                try:
                    github.fetch(
                        self._settings(opened),
                        opened.remote,
                        opened.root,
                        executable=self._git_executable,
                        min_age=REFRESH_EVERY,
                        max_bytes=None if opened.pinned else self.visitor_max_bytes,
                    )
                except (RepoTooLarge, FetchFailed) as exc:
                    # a visitor repo keeps its open's rules (security review P8): over the limit,
                    # or anonymously refused, it is removed
                    refused = isinstance(exc, FetchFailed) and exc.public() in (
                        github.NO_ACCESS,
                        github.AUTH_FAILED,
                    )
                    if opened.pinned or not (refused or isinstance(exc, RepoTooLarge)):
                        raise
                    self._unregister(repo_id)
                    github.remove_clone(opened.root)
                    if refused:
                        raise RepoUnavailable(UNAVAILABLE) from None
                    raise
            return self._detail(opened)

    def github_ids(self) -> list[str]:
        """The pinned GitHub repos: what the timed refresh fetches (never a visitor's, §19.2)."""
        with self._lock:
            return [o.repo_id for o in self._opened.values() if o.remote and o.pinned]

    def list(self) -> list[RepoSummary]:
        """The pinned repos in the order they were opened, then the most recently opened visitor
        repos (design §19.1). A visitor repo removed or broken meanwhile is left out."""
        with self._lock:
            pinned = [o.repo_id for o in self._opened.values() if o.pinned]
        listed: list[RepoSummary] = [self.get(repo_id) for repo_id in pinned]
        for source, _, _ in self.visitors():
            if len(listed) == len(pinned) + RECENT_VISITORS:
                break
            try:
                listed.append(self.get(repo_id_for(source.canonical)))
            except LitePromptError as exc:
                log.warning("not listing %s: %s", source.canonical, exc.public())
        return listed

    def _detail(self, opened: _Opened) -> RepoDetail:
        git = self._git_for(opened)
        sha = git.resolve_commit(opened.rev(opened.ref))
        tag = None
        if sha is None and opened.remote is not None and opened.ref != "HEAD":
            # a cache clone's tags are plain tags; a remote branch of the same name wins
            tag = sha = git.resolve_commit(f"refs/tags/{opened.ref}")
        if sha is None:
            if git.resolve_commit(opened.rev("HEAD")) is None:
                raise SourceError(f"{opened.source} has no commits yet")
            raise SourceError(f"ref {opened.ref!r} does not name a commit in {opened.source}")
        self._remember(opened.repo_id, sha)
        branch: str | None
        if opened.remote is not None:
            branch = None if tag else opened.ref
            if opened.ref == "HEAD":
                tracking = git.run("rev-parse", "--abbrev-ref", opened.rev("HEAD")).strip()
                branch = tracking.removeprefix("origin/")
        elif opened.ref == "HEAD":
            branch = git.current_branch()
        else:
            branch = opened.ref if git.has_branch(opened.ref) else None
        return RepoDetail(
            repo_id=opened.repo_id,
            pinned=opened.pinned,
            name=opened.name,
            kind="github" if opened.remote else "local",
            source=opened.source,
            ref=opened.ref,
            sha=sha,
            branch=branch,
        )
