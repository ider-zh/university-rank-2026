"""Bridge pending video calls to the project's existing read-only gateway sampler."""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path
import sys

from backend.harness import jobs


def pending(root):
    with jobs.ledger(root) as db:
        records = db.execute("SELECT key,started,receipt FROM turns WHERE bill IS NULL ORDER BY started").fetchall()
    for key, started, raw in records:
        receipt = json.loads(raw)
        if receipt["simulated"] or not receipt.get("ended") or not receipt.get("requests"):
            continue
        request, = receipt["requests"]
        yield (key, [request["id_sha256"], int(datetime.fromisoformat(started).timestamp()),
                     int(datetime.fromisoformat(receipt["ended"]).timestamp()), False])


def apply(root, invoices):
    if type(invoices) is not list or len(invoices) != 1 or not isinstance(invoices[0], str):
        raise ValueError("one invoice required")
    for key, window in pending(root):
        if window[0] == invoices[0].partition("|")[0]:
            return jobs.settle(root, key, invoices)["usage"]
    raise ValueError("unmatched receipt")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("pending", "apply"))
    mode = parser.parse_args().action
    root = Path(os.environ["UNIRANK_DATA_ROOT"]) / "school-video" / "ownership"
    if not root.is_absolute() or not (root / "turns.sqlite").is_file():
        return "missing video ledger"
    try:
        if mode == "pending":
            print(json.dumps([item for _, item in pending(root)][:1]))
        else:
            print(json.dumps(apply(root, json.loads(sys.stdin.buffer.read(8192)))))
    except Exception:
        return "settlement deferred"


if __name__ == "__main__":
    sys.exit(main())
