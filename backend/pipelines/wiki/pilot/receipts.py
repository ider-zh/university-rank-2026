"""Roll up verified receipts on the authorized SSH client, without revealing IDs."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import time
from backend.pipelines.wiki.pilot.status import wire


def summarize(events, receipts):
    result = {}
    for e in events:
        key = hashlib.sha256(wire(e, int(time.time()))).hexdigest()
        path = receipts/key
        status = path.read_text() if path.exists() else "pending"
        kind = e["kind"]
        counts = result.setdefault(kind, Counter())
        counts[status] += 1
        if status in ("accepted_verified", "duplicate_verified"):
            if kind == "output":
                counts[e["action"]] += e.get("count", 1)
            if kind == "usage":
                counts["tokens"] += e["tokens"]
            if kind == "task":
                counts["succeeded" if e["ok"] else "failed"] += 1
    return result


if __name__ == "__main__":
    entries = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
    print(json.dumps(summarize(entries, Path(sys.argv[2])), indent=2, sort_keys=True))
