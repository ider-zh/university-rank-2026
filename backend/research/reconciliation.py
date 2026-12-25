"""Local model-call accounting. No gateway access or inference from this module."""
import json
from pathlib import Path
import re
import sqlite3
import time

from backend.status.metrics import event
from .tools import Fault

UNKNOWN = "execution_unknown"
SENT = "model_dispatch"
# Earlier builds combined a client deadline and an OS error in runtime-unavailable.
UNCERTAIN = {"runtime-unavailable", "timeout-no-step-start", "timeout-after-step-start"}


def outcome(task, result):
    """Interpret old rows conservatively without rewriting the original receipt."""
    if result.get("reconciliation") == "closed_without_result":
        return result
    reason = result.get("issues", {}).get("opencode") or result.get("reason")
    if reason in UNCERTAIN or result.get("state") in (UNKNOWN, SENT):
        return dict(result, task=task, state=UNKNOWN, reconciliation="pending",
                    reason=reason or "dispatch-interrupted")
    return result


def pending(db, now=None):
    """Compare active leases with durable dispatch markers and historical timeouts."""
    now = int(time.time()) if now is None else now
    for key, attempts, expires, payload in db.execute(
            "SELECT id,attempts,expires,result FROM tasks WHERE result IS NOT NULL"):
        raw = json.loads(payload)
        if raw["state"] == SENT and expires > now:
            continue
        interpreted = outcome(key, raw)
        if interpreted["state"] == UNKNOWN:
            yield {"task": key, "attempts": attempts, "reason": interpreted["reason"],
                   "state": UNKNOWN, "reconciliation": "pending",
                   "diagnostics": raw.get("diagnostics"),
                   "dispatch_at": raw.get("dispatch_at"), "elapsed_s": raw.get("elapsed_s")}


def inspect(root):
    path = (Path(root) / "research.db").resolve()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        db.execute("PRAGMA query_only=ON")
        return list(pending(db))
    finally:
        db.close()


def reconcile(store, receipt):
    """Manual closure only. A review can never authorize retries or mint a fact."""
    if (not isinstance(receipt, dict)
            or set(receipt) != {"task", "request_sha256", "evidence_sha256", "conclusion", "link"}
            or any(not isinstance(receipt[k], str) or not re.fullmatch("[a-f0-9]{64}", receipt[k])
                   for k in ("task", "request_sha256", "evidence_sha256"))
            or receipt["conclusion"] != "closed_without_result" or receipt["link"] != "exact"):
        raise Fault("unverified-reconciliation")
    key = receipt["task"]
    with store.write():
        item = store.db.execute("SELECT result FROM tasks WHERE id=?", (key,)).fetchone()
        if not item or not item[0]:
            raise Fault("not-pending")
        raw = json.loads(item[0])
        if raw.get("receipt") == receipt:
            return dict(state="closed_without_result", task=key, reused=True)
        if not any(x["task"] == key for x in pending(store.db)):
            raise Fault("not-pending")
        recorded = raw.get("diagnostics", {}).get("request_sha256")
        if recorded and recorded != receipt["request_sha256"]:
            raise Fault("request-mismatch")
        if store.db.execute(
                "SELECT 1 FROM tasks WHERE json_extract(result,'$.receipt.request_sha256')=?",
                (receipt["request_sha256"],)).fetchone():
            raise Fault("duplicate-request")
        final = dict(raw, state="error", reconciliation="closed_without_result", receipt=receipt,
                     reconciled_at=int(time.time()), reason="no-model-output", prior_reason=raw.get("reason"))
        store.db.execute("UPDATE tasks SET token=NULL,expires=0,result=? WHERE id=?",
                         (json.dumps(final, ensure_ascii=False), key))
        # Replace only a quarantined, never-shipped pre-fix event at explicit closure.
        store.db.execute("DELETE FROM outbox WHERE kind='task' AND id=?",
                         (event("research", "task", key, ok=False)["id"],))
        store.event("task", key, ok=False)
    return dict(state="closed_without_result", task=key, reused=False)
