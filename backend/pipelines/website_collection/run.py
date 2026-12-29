"""One-shot website workflow. All metrics remain in the private local event spool."""

import argparse
import hashlib
import sys
import threading
import time
from datetime import date

from build import build
from collect import PROJECT, Path, encode, put
from extract import supplement
from legacy import export
from sites import collect, fetch
from snapshot import snapshot

sys.path.insert(0, str(PROJECT))
from backend.status.metrics import event, validate
from backend.pipelines import outbox


def run(args):
    cache = args.cache
    cache.mkdir(exist_ok=True, parents=True)
    phases = ["snapshot", "legacy", "sites", "build"] if args.fetch else ["build"]
    pending = len(phases)
    done = threading.Event()
    lock = threading.Lock()

    def emit(kind, key, at=None, **fields):
        try:
            obj = event("website-collection", kind, key, at=at, **fields)
            validate(obj, int(time.time()))
            if outbox.enabled():
                if not outbox.enqueue(obj):
                    raise ValueError("Status enqueue failed")
                return
            with lock, (cache / "events.jsonl").open("ab") as f:
                f.write(encode(obj) + b"\n")
        except (OSError, ValueError, KeyError):
            print("Local metrics unavailable", file=sys.stderr)

    def beat():
        while True:
            now = int(time.time())
            emit(
                "heartbeat",
                now,
                at=now,
                active=int(pending > 0),
                backlog=max(0, pending - 1),
            )
            if done.wait(30):
                break

    worker = threading.Thread(target=beat, daemon=True)
    worker.start()
    try:
        for phase in phases:
            ok = False
            try:
                if phase == "snapshot":
                    snapshot(cache)
                elif phase == "legacy":
                    export(cache)
                elif phase == "sites":
                    collect(cache, args.pilot)
                    fetch(cache, "https://english.pku.edu.cn")
                    fetch(cache, "https://www.fukuoka-u.ac.jp/")
                    supplement(cache)
                else:
                    build(cache, args.output, args.as_of)
                    written = args.output / "social_accounts.jsonl"
                    now = int(time.time())
                    data = written.read_bytes()
                    digest = hashlib.sha256(data).hexdigest()
                    marker = cache / "last-output"
                    if not marker.exists() or marker.read_text() != digest:
                        action = "updated" if marker.exists() else "added"
                        emit(
                            "output",
                            f"{args.batch}:{args.as_of}:{digest}:{action}",
                            at=now,
                            count=1,
                            action=action,
                        )
                        put(marker, digest.encode())
                ok = True
            finally:
                pending -= 1
                emit("task", f"{args.batch}:{phase}", ok=ok)
    finally:
        done.set()
        worker.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--pilot", type=Path)
    run(parser.parse_args())
