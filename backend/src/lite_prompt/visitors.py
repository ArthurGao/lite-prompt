"""Served mode's open box (design §19): a visitor opens any public GitHub repo, within the
`[open]` limits of the deploy config.

- GitHub sources only, parsed strictly (a local path is a 400: served mode never looks at its
  own file system for a visitor). A configured repo is just returned.
- Every POST with a well-formed source counts against its client address's hourly limit
  (sliding window), whatever happens next: a failed open costs a network round trip too, and
  probing for repo names is bounded the same way. A refused (429) one does not count.
- One clone at a time: an open that needs the network while another repo's clone runs is
  `Busy`, unless that repo is open already (then it is shown as cached, without a fetch); an
  open of the repo being cloned waits for that clone (at most MAX_WAITERS do: each holds a
  server thread; more are `Busy`).
- After a clone, the least recently opened visitor repos beyond `max_repos` are removed (never
  a pinned one, never one held by a request: `Repos.remove_visitors`).
- The visitor list is kept in `<cache>/visitors.json` (source, ref, last opened), written
  atomically after each change and read back at start without network.
"""

import json
import logging
import math
import os
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from lite_prompt import github
from lite_prompt.contracts import OpenLimits, RepoDetail
from lite_prompt.deploy_config import OpenConfig
from lite_prompt.errors import Busy, LitePromptError, NotFound, RateLimited, SourceError
from lite_prompt.github import MB
from lite_prompt.sources import Repos, repo_id_for

log = logging.getLogger("lite_prompt.visitors")

HOUR = 3600.0
VISITORS_FILE = "visitors.json"
MAX_CLIENTS = 4096  # client addresses remembered before the idle ones are dropped
MAX_WAITERS = 2  # opens waiting for the clone of their repo; each holds a server thread
BUSY = "another repository is being cloned; try again shortly"


class RateLimiter:
    """At most `limit` hits per key in any `window` seconds (a sliding window). `message`: what
    a refused hit says, as `error` (RateLimited, 429, unless the caller names another)."""

    def __init__(
        self,
        limit: int,
        window: float = HOUR,
        *,
        message: str,
        clock: Callable[[], float] = time.time,
        error: Callable[[str], LitePromptError] = RateLimited,
    ) -> None:
        self.limit = limit
        self.window = window
        self.message = message
        self.clock = clock
        self.error = error
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> None:
        """Count one hit for `key`, or raise RateLimited (not counted) when it is at the limit."""
        now = self.clock()
        with self._lock:
            if len(self._hits) >= MAX_CLIENTS and key not in self._hits:
                for idle in [k for k, q in self._hits.items() if q[-1] <= now - self.window]:
                    del self._hits[idle]
                # still full: forget the keys whose last hit is oldest (Codex P8); one of them
                # may come back sooner than its limit allows, the table stays bounded
                while len(self._hits) >= MAX_CLIENTS:
                    oldest = min(self._hits, key=lambda k: self._hits[k][-1])
                    del self._hits[oldest]
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                raise self.error(self.message)
            hits.append(now)

    def full(self, key: str) -> bool:
        """Whether `key` is at the limit now, i.e. its next hit would be refused; counts nothing."""
        now = self.clock()
        with self._lock:
            hits = self._hits.get(key)
            return hits is not None and sum(t > now - self.window for t in hits) >= self.limit


class Visitors:
    """Opening public GitHub repos from the page in served mode (design §19.2)."""

    def __init__(
        self, repos: Repos, config: OpenConfig, *, clock: Callable[[], float] = time.time
    ) -> None:
        self.repos = repos
        self.config = config
        self.clock = clock
        limit = config.opens_per_ip_per_hour
        self.limiter = RateLimiter(
            limit,
            message=f"at most {limit} repositories an hour can be opened from one address; "
            "try again later",
            clock=clock,
        )
        self.path = repos.github_settings.cache_dir / VISITORS_FILE
        repos.visitor_max_bytes = config.max_clone_mb * MB
        self._slot: str | None = None  # the canonical source being cloned
        self._slot_free = threading.Condition()
        self.waiting = 0  # opens waiting for the running clone (of their own repo)
        self._save_lock = threading.Lock()

    def limits(self) -> OpenLimits:
        c = self.config
        return OpenLimits(
            clone_timeout_s=c.clone_timeout_s,
            max_clone_mb=c.max_clone_mb,
            max_repos=c.max_repos,
            opens_per_ip_per_hour=c.opens_per_ip_per_hour,
        )

    def open(self, text: str, ref: str | None, client: str) -> RepoDetail:
        try:
            source = github.parse_source(text)
        except SourceError:
            raise SourceError(
                "only a public GitHub repository can be opened here: owner/repo or its URL"
            ) from None
        ref = github.check_ref(ref or "HEAD")
        self.limiter.hit(client)
        repo_id = repo_id_for(source.canonical)
        if self.repos.is_pinned(repo_id):
            return self.repos.get(repo_id)
        with self._turn(source.canonical) as network:
            try:
                detail = self.repos.open_visitor(
                    source,
                    ref,
                    now=self.clock(),
                    timeout=self.config.clone_timeout_s,
                    max_bytes=self.config.max_clone_mb * MB,
                    network=network,
                )
            except NotFound:  # not open (network=False) or being removed: needs a clone
                raise Busy(BUSY) from None
            if network:
                self.repos.remove_visitors(self.config.max_repos, protect=repo_id)
        self._save()
        return detail

    @contextmanager
    def _turn(self, canonical: str) -> Iterator[bool]:
        """The clone slot: True while this caller holds it; False when another repo's clone
        runs (the caller may still show an open repo as cached). An open of the repo being
        cloned waits for that clone, then takes its own turn (its clone is then a no-op)."""
        with self._slot_free:
            if self._slot == canonical:
                if self.waiting >= MAX_WAITERS:
                    raise Busy(BUSY)
                self.waiting += 1
                try:
                    while self._slot == canonical:
                        self._slot_free.wait()
                finally:
                    self.waiting -= 1
            mine = self._slot is None
            if mine:
                self._slot = canonical
        if not mine:
            yield False
            return
        try:
            yield True
        finally:
            with self._slot_free:
                self._slot = None
                self._slot_free.notify_all()

    def _save(self) -> None:
        with self._save_lock:  # the list read under it too: the last write is the newest
            entries = [
                {"source": f"{s.owner}/{s.repo}", "ref": ref, "last_opened": at}
                for s, ref, at in self.repos.visitors()
            ]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".visitors.", dir=self.path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(entries, handle, indent=1)
                os.replace(tmp, self.path)
            except BaseException:
                Path(tmp).unlink(missing_ok=True)
                raise

    def restore(self) -> int:
        """Re-register the visitor repos of an earlier run, without network; entries whose
        clone is gone (or unreadable) are dropped. How many were restored."""
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0
        except (OSError, ValueError) as exc:
            log.warning("ignoring %s: %s", self.path, exc)
            entries = []
        restored = 0
        for entry in entries if isinstance(entries, list) else []:
            try:
                source = github.parse_source(str(entry["source"]))
                ref = github.check_ref(str(entry["ref"]))
                at = float(entry["last_opened"])
                if not math.isfinite(at):
                    raise ValueError("not a time")
            except (KeyError, TypeError, ValueError, SourceError):
                log.warning("ignoring a malformed entry in %s", self.path)
                continue
            restored += self.repos.restore_visitor(source, ref, at)
        self.repos.remove_visitors(self.config.max_repos)
        self._save()
        return restored
