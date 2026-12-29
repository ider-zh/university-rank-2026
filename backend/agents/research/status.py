"""Durable local outbox. Shipping is a separate operator command, disabled by default."""
from contextlib import contextmanager
import threading
import time

from backend.harness.delivery import deliver, enabled
from backend.status.metrics import event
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
    if not enabled():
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
        if not deliver(row["payload"], module="research"):
            return {"state": "deferred", "sent": sent}
        with store.write():
            store.db.execute("DELETE FROM outbox WHERE kind=? AND id=?", (row["kind"], row["id"]))
        sent += 1
        time.sleep(1)
    return {"state": "sent", "sent": sent}
