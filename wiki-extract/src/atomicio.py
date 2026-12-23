"""Crash-safe file replacement helpers shared by cache and run artifacts.

The final path is never written in place.  Each writer uses its own temporary
file (including pid/thread/random suffix), fsyncs it, and only then performs
``os.replace``.  Readers therefore observe either the previous complete file
or the new complete file; two writers can never truncate the same ``.tmp``
path.  Best-effort directory fsync makes the rename durable on local POSIX
filesystems.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Union

PathLike = Union[str, Path]


def fsync_directory(path: Path) -> None:
    if not hasattr(os, "O_DIRECTORY"):
        return
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_text(path: PathLike, text: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent, text=True
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        # Windows can briefly deny replacement when several writers replace the
        # same destination or an indexer/AV has the just-written file open.
        # Retry the rename with the unique temp file still intact.
        last_error: OSError | None = None
        for attempt in range(20):
            try:
                os.replace(tmp_path, target)
                last_error = None
                break
            except PermissionError as exc:
                last_error = exc
                if attempt == 19:
                    raise
                time.sleep(min(0.2, 0.01 * (attempt + 1)))
        if last_error is not None:
            raise last_error
        fsync_directory(target.parent)
    except BaseException:
        try:
            tmp_path.unlink()
        except FileNotFoundError:
            pass
        raise
