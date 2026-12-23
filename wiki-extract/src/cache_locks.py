"""Per-key cross-process locks for shared extraction caches.

Unlike one batch-global cache mutex, these locks serialize only writers of
the same logical resource (one Wikidata entity, one Wikipedia title/revision,
one model prompt, or the small index read-modify-write critical section).
Network and model calls for different schools therefore run concurrently.
"""

from __future__ import annotations

import hashlib
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .locks import BatchLock, CacheContention, LockError

DEFAULT_KEY_WAIT = 300.0
DEFAULT_POLL = 0.1


class CacheKeyLocks:
    def __init__(self, root: str | Path, owner: str, *,
                 wait: float = DEFAULT_KEY_WAIT, poll: float = DEFAULT_POLL):
        self.root = Path(root)
        self.owner = owner
        self.wait = max(0.0, float(wait))
        self.poll = max(0.01, float(poll))

    def lock_path(self, namespace: str, key: str) -> Path:
        digest = hashlib.sha256(f"{namespace}\0{key}".encode("utf-8")).hexdigest()
        return self.root / namespace / f"{digest}.lock"

    @contextmanager
    def acquire(self, namespace: str, key: str, *,
                wait: float | None = None,
                retry_after: float | None = None) -> Iterator[BatchLock]:
        path = self.lock_path(namespace, key)
        lock = BatchLock(path, self.owner)
        timeout = self.wait if wait is None else max(0.0, float(wait))
        deadline = time.monotonic() + timeout
        last: LockError | None = None
        while True:
            try:
                lock.acquire()
                break
            except LockError as exc:
                last = exc
                if time.monotonic() >= deadline:
                    scope = "cache_index" if namespace == "wikipedia-index" else "cache_key"
                    raise CacheContention(
                        f"timed out after {timeout:.1f}s waiting for {namespace} lock "
                        f"for key sha256:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}: {exc}",
                        scope=scope,
                        retry_after=retry_after,
                    ) from exc
                time.sleep(min(self.poll, max(0.0, deadline - time.monotonic())))
        try:
            yield lock
        finally:
            lock.release()
