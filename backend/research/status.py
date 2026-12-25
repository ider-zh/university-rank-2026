"""Durable local outbox. Shipping is a separate operator command, disabled by default."""
from contextlib import contextmanager
import json
import os
import re
import subprocess
import threading
import time

from backend.status.metrics import event, validate
from .reconciliation import pending
from .store import Store


@contextmanager
def heartbeat(store):
    stop = threading.Event()

    def sample():
        child = Store(store.root, store.schools)
        try:
            while not stop.wait(30):
                child.heartbeat()
        finally:
            child.db.close()

    store.heartbeat()
    worker = threading.Thread(target=sample, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()
        store.heartbeat()


def flush(store, limit=60):
    alias = os.getenv("STATUS_SSH", "")
    if os.getenv("STATUS_ENABLED") != "1" or not re.fullmatch(r"[a-zA-Z0-9][\w.-]*", alias):
        return {"state": "disabled"}
    sent = 0
    for _ in range(limit):
        # A pre-fix outbox may already contain a false terminal event. Quarantine it
        # without deleting the historical receipt or blocking unrelated events.
        held = {event("research", "task", item["task"], ok=False)["id"]
                for item in pending(store.db)}
        rows = store.db.execute("SELECT * FROM outbox ORDER BY kind='heartbeat' DESC,rowid")
        row = next((r for r in rows if r["kind"] != "task" or r["id"] not in held), None)
        rows.close()
        if not row:
            break
        for attempt in range(3):
            try:
                item = json.loads(row["payload"])
                validate(item, int(time.time()))
                if item["module"] != "research" or len(row["payload"].encode()) > 1024:
                    raise ValueError()
                proc = subprocess.run(
                    ["ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", alias,
                     "python3 ~/project/unirank-status/metrics.py"],
                    input=row["payload"].encode(), timeout=8, capture_output=True, check=True)
                if proc.stdout.strip() not in (b"accepted", b"duplicate"):
                    raise ValueError()
                break
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
                if attempt == 2:
                    return {"state": "deferred", "sent": sent}
                time.sleep(2 ** attempt)
        with store.write():
            store.db.execute("DELETE FROM outbox WHERE kind=? AND id=?", (row["kind"], row["id"]))
        sent += 1
        time.sleep(1)
    return {"state": "sent", "sent": sent}
