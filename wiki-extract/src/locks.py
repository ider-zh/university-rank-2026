"""Cross-process single-writer lock for one batch.

The mutex is owned by the **open file descriptor**, not by the file's content:

* POSIX uses ``fcntl.flock``; the kernel drops the lock the moment the holding
  process exits or crashes, so a leftover file can never block a restart and
  there is no stale timeout to wait out.
* Windows uses ``msvcrt.locking`` on the first byte, which the OS also releases
  when the process ends.

Because only the descriptor that holds the lock can unlock it, a process that
failed to acquire can never release (or delete) the holder's lock — not even
when both use the same owner id. The file itself is never unlinked, which also
avoids the classic "recreate the file another process is locking" race.

The file still carries a small JSON payload (owner, pid, host, token, time) for
diagnostics; it is overwritten in place without ever shrinking below one byte.

This is intentionally dependency-free and never touches credentials or the
network.
"""

from __future__ import annotations

import json
import os
import socket
import time
import uuid
from pathlib import Path

try:  # POSIX
    import fcntl  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
    import msvcrt  # type: ignore[import-not-found]


class LockError(RuntimeError):
    pass


class CacheContention(LockError):
    """A bounded cache key/index wait expired; the work may be deferred safely.

    This is intentionally distinct from an unknown lock failure.  Queue
    consumers may retry this class without charging a business attempt, while
    ordinary ``LockError`` call sites keep their existing failure semantics.
    """

    def __init__(self, message: str, *, scope: str = "cache_key",
                 retry_after: float | None = None):
        super().__init__(message)
        self.scope = scope
        self.retry_after = retry_after


def _try_lock(fd: int) -> bool:
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True
    os.lseek(fd, 0, os.SEEK_SET)
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    return True


def _unlock(fd: int) -> None:
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        return
    try:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


class BatchLock:
    def __init__(self, path: str | Path, owner: str, *, stale_after: float | None = None):
        self.path = Path(path)
        self.owner = owner
        # Kept for call-site compatibility only: an OS lock has no staleness.
        self.stale_after = stale_after
        self._fd: int | None = None
        self._token: str | None = None

    def _holder(self) -> str:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return "another process"
        return (f"{data.get('owner')} (pid {data.get('pid')} on {data.get('host')})")

    def acquire(self) -> "BatchLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if not _try_lock(fd):
                raise LockError(f"batch is locked by {self._holder()}")
            token = uuid.uuid4().hex
            payload = json.dumps({"owner": self.owner, "pid": os.getpid(),
                                  "host": socket.gethostname(), "at": time.time(),
                                  "token": token}).encode("utf-8")
            # Overwrite in place, never truncating: the locked byte must survive.
            size = os.fstat(fd).st_size
            if len(payload) < size:
                payload = payload.ljust(size, b" ")
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, payload)
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd
        self._token = token
        return self

    def release(self) -> None:
        fd = self._fd
        if fd is None:
            return  # nothing held: a failed acquirer must never touch the holder
        self._fd = None
        self._token = None
        try:
            _unlock(fd)
        finally:
            os.close(fd)

    def __enter__(self) -> "BatchLock":
        return self.acquire()

    def __exit__(self, *exc) -> None:
        self.release()
