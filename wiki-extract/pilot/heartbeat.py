"""Sidecar with independent lifecycle, shared Jack v1 adapter, no production writes."""
import json
from pathlib import Path
import time
from backend.status.metrics import event, validate


def sample(root, now):
    tasks = [json.loads(p.read_text()) for p in (root/"tasks").glob("*.json")]
    size = 2 * len(json.loads((root/"pilot/roster.json").read_text(encoding="utf-8")))
    active = sum(t["status"] == "running" for t in tasks)
    entry = event("wiki", "heartbeat", now, at=now, active=active, backlog=size-len(tasks))
    validate(entry, now)
    return entry


if __name__ == "__main__":
    while True:
        tick = sample(Path("."), int(time.time()))
        with open("heartbeat.jsonl", "a") as f:
            print(json.dumps(tick), file=f)
        if not tick["active"] and not tick["backlog"]:
            break
        time.sleep(30)
