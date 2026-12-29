"""Sanitised operator failures outside the per-school source and runtime receipts."""

import re
import time
from contextlib import contextmanager
from pathlib import Path

from ..store import digest, encode
from .acquire import cause, now


def record_failure(root, stage, operation, exc, *, subject=None, ref=None):
    """One immutable file per exception. Preserve the original error if disk write fails."""
    if stage not in {
        "harness",
        "model",
        "persist",
        "project",
        "parse",
        "validate",
        "gateway",
        "extract",
        "skill",
        "search",
        "download",
        "fetch",
    }:
        stage = "harness"
    safe_op = (
        operation if type(operation) is str and re.fullmatch(r"[a-z0-9-]{1,50}", operation) else "unknown"
    )
    key = ref if type(ref) is str and re.fullmatch(r"[a-f0-9]{64}", ref) else None
    q = subject if type(subject) is str and re.fullmatch(r"Q[1-9]\d{0,11}", subject) else None
    reason = getattr(exc, "code", None)
    if not isinstance(reason, str) or not re.fullmatch("[a-z0-9-]{1,60}", reason):
        reason = "operation-failed"
    trace = cause(exc)
    trace["frames"] = [
        {"file": x["file"], "line": x["line"], "fn": x["fn"]}
        for x in trace["frames"]
        if re.fullmatch(r"[a-zA-Z0-9_]{1,60}\.py", x["file"]) and re.fullmatch("[A-Za-z0-9_]{1,70}", x["fn"])
    ]
    row = dict(
        qid=q,
        stage=stage,
        code=stage + "." + reason,
        phase=safe_op,
        reference=key,
        checkpoint="inspect-ledger-no-dispatch",
        at=now(),
        **trace,
    )
    item = Path(root) / "incident-log"
    item.mkdir(mode=0o700, parents=True, exist_ok=True)
    if item.resolve() != item.absolute():
        raise OSError("indirect diagnostics path")
    path = item / (str(time.time_ns()) + "-" + digest(row) + ".json")
    with path.open("xb") as target:
        target.write((encode(row) + "\n").encode())
    return path


@contextmanager
def capture(root, stage, operation, *, subject=None, ref=None):
    try:
        yield
    except Exception as exc:
        try:
            record_failure(root, stage, operation, exc, subject=subject, ref=ref)
        except OSError:
            raise RuntimeError("operator-incident-write-failed") from None
        raise
