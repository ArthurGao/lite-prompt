"""Opened repositories (design §5, §6). P0: local paths; GitHub sources come in P4."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from lite_prompt.contracts import RepoDetail, RepoSummary
from lite_prompt.errors import GitError, NotFound, SourceError
from lite_prompt.git import Git


def repo_id_for(canonical_source: str) -> str:
    return hashlib.sha256(canonical_source.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class _Opened:
    repo_id: str
    root: Path
    ref: str

    @property
    def source(self) -> str:
        return str(self.root)


class Repos:
    """The repositories opened in this process, by id; the ref is resolved on every `get`."""

    def __init__(self, *, git_executable: str = "git") -> None:
        self._git_executable = git_executable
        self._opened: dict[str, _Opened] = {}

    def _git(self, cwd: Path) -> Git:
        return Git(cwd, executable=self._git_executable)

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
        opened = _Opened(repo_id_for(str(root)), root, ref)
        known = self._opened.get(opened.repo_id)
        if known is not None and known.root != root:
            raise SourceError(f"repo id collision: {root} and {known.root} share {opened.repo_id}")
        detail = self._detail(opened)  # validates the ref before registering
        self._opened[opened.repo_id] = opened
        return detail

    def get(self, repo_id: str) -> RepoDetail:
        opened = self._opened.get(repo_id)
        if opened is None:
            raise NotFound(f"no open repository {repo_id}")
        return self._detail(opened)

    def list(self) -> list[RepoSummary]:
        return [self._detail(o) for o in self._opened.values()]

    def _detail(self, opened: _Opened) -> RepoDetail:
        git = self._git(opened.root)
        sha = git.resolve_commit(opened.ref)
        if sha is None:
            if git.resolve_commit("HEAD") is None:
                raise SourceError(f"{opened.source} has no commits yet")
            raise SourceError(f"ref {opened.ref!r} does not name a commit in {opened.source}")
        if opened.ref == "HEAD":
            branch = git.current_branch()
        else:
            branch = opened.ref if git.has_branch(opened.ref) else None
        return RepoDetail(
            repo_id=opened.repo_id,
            name=opened.root.name,
            kind="local",
            source=opened.source,
            ref=opened.ref,
            sha=sha,
            branch=branch,
        )
