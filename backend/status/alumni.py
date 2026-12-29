"""Alumni checkpoints. Each producer owns its counters, publication owns school outcomes."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time

STAGES = {
    "data": ("scan", "match", "rank"),
    "agent": ("review", "vision", "translate"),
    "media": ("fetch", "compose", "upload"),
    "publish": ("publish", "withdraw"),
}
COUNTS = {
    "data": "official shards shardsTotal relations matched single bilingual unranked pools candidates unique",
    "agent": ("claimed checked reused pending retry personPassed personPending photoPassed photoPending "
              "textPassed textPending requests receipts tokens costMicros budgetMicros backoff"),
    "media": "sprites verified",
    "publish": "withdrawn rebuild",
}
REASONS = ("budget", "receipt", "input", "rate", "network", "review", "storage", "validation")
TERMINAL = ("published", "empty", "deferred", "failed")
REQUIRED = {"run", "start", "source", "seq", "stage", "state", "target", "counts"}
OPTIONAL = {"reason", "version", "active", "backlog", "school", "result", "people", "change"}


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def identity(p):
    return f"{p['run']}:{p['source']}:{p['seq']}"


def validate_progress(item):
    p = item["progress"]
    source, counts = p["source"], p["counts"]
    numbers = {k: p[k] for k in ("start", "seq", "target", "active", "backlog", "people") if k in p}
    if (not REQUIRED <= p.keys() <= REQUIRED | OPTIONAL
            or not re.fullmatch("[a-f0-9]{64}", p["run"])
            or item["id"] != digest(identity(p))
            or p["stage"] not in STAGES[source]
            or p["state"] not in ("running", "waiting", "done", "failed")
            or ("reason" in p and p["reason"] not in REASONS)
            or ("version" in p and not re.fullmatch("[a-f0-9]{8,64}", p["version"]))
            or not isinstance(counts, dict) or not counts.keys() <= set(COUNTS[source].split())
            or any(type(n) is not int or not 0 <= n < 2**53 for n in (*numbers.values(), *counts.values()))
            or not 1 <= p["start"] <= item["at"] or not p["seq"] or not p["target"]
            or max(p.get("active", 0), p.get("backlog", 0)) > 10**9
            or len(json.dumps(item, separators=(",", ":"))) >= 1024):
        raise ValueError("Invalid alumni checkpoint")
    for key, limit in (("shards", "shardsTotal"), ("matched", "relations"), ("unique", "candidates"),
                       ("checked", "claimed"), ("verified", "sprites"), ("receipts", "requests")):
        if limit in counts and counts.get(key, 0) > counts[limit]:
            raise ValueError("Inconsistent alumni coverage")
    if (any(counts.get(k, 0) > p["target"] for k in ("official", "pools", "sprites", "verified", "withdrawn", "rebuild"))
            or counts.get("candidates", 0) > p["target"] * 100):
        raise ValueError("Invalid alumni denominator")
    if {"school", "result", "people", "change"} & p.keys():
        if (source != "publish" or not re.fullmatch("[a-f0-9]{64}", p["school"])
                or p["result"] not in (*TERMINAL, "pending", "withdrawn")
                or ("people" in p) != (p["result"] == "published")
                or not 1 <= p.get("people", 1) <= 16
                or ("change" in p and ("people" not in p or p["change"] not in ("added", "updated")))):
            raise ValueError("Invalid alumni result")


def _events(row, now, *, preview):
    from .metrics import event, validate

    p = dict(row)
    live = p.pop("live")
    if type(live) is not bool or live == preview:
        raise ValueError("Checkpoint origin does not match import mode")
    at = p.pop("at")
    if not isinstance(p["run"], str) or not p["run"].strip():
        raise ValueError("Missing batch")
    p["run"] = digest(p["run"])
    if "school" in p:
        if not re.fullmatch("Q[1-9][0-9]*", p["school"]):
            raise ValueError("Invalid school")
        p["school"] = digest(p["school"])
    key = identity(p)
    items = [event("alumni", "progress", key, at=at, progress=p)]
    if "active" in p and "backlog" in p:
        items.append(event("alumni", "heartbeat", key, at=at, active=p["active"], backlog=p["backlog"]))
    if p["state"] in ("done", "failed") and "school" not in p:
        items.append(event("alumni", "task", key, at=at, ok=p["state"] == "done"))
    if "change" in p:
        items.append(event("alumni", "output", f"{p['run']}:{p['school']}", at=at, action=p["change"]))
    for item in items:
        validate(item, now)
    return items


def append(path, **row):
    _events(row, int(time.time()), preview=row["live"] is False)
    with Path(path).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, separators=(",", ":")) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


def ingest(path, db=None, *, enqueue=None, preview=False):
    from . import metrics

    if ((db is None) == (enqueue is None)
            or preview and (enqueue or db.execute("PRAGMA database_list").fetchone()[2])):
        raise ValueError("One destination required")
    now = int(time.time())
    count = 0
    with path.open("rb") as stream:
        for line in stream:
            if not line.endswith(b"\n"):
                raise ValueError("Incomplete checkpoint")
            for item in _events(json.loads(line), now, preview=preview):
                if enqueue:
                    if not enqueue(item):
                        raise ValueError("Outbox unavailable")
                else:
                    metrics.record(db, item, now)
                    metrics.verify(db, item)
                count += 1
    return count


def sample(db, now, *, offline=False):
    history = db.execute("""
        SELECT max(json_extract(data,'$.progress.start')),
               max(at) FILTER (WHERE json_extract(data,'$.progress.result')='published'),
               max(at) FILTER (WHERE json_extract(data,'$.progress.state')='done'
                               AND json_extract(data,'$.progress.source')='publish')
        FROM events WHERE module='alumni' AND kind='progress' AND at<=?
          AND (json_extract(data,'$.progress.source')='data')=?""", (now, offline)).fetchone()
    start, last_publish, last_done = history
    if not start:
        return {"state": "unconnected"}
    latest, schools = {}, {}
    batch = None
    for raw, in db.execute("""SELECT data FROM events WHERE module='alumni' AND kind='progress'
                              AND at BETWEEN ? AND ?""", (start, now)):
        item = json.loads(raw)
        p = item["progress"]
        if p["start"] != start or (p["source"] == "data") != offline:
            continue
        current = p["run"], p["target"]
        if batch and batch != current:
            raise ValueError("Conflicting alumni batch")
        batch = current
        p["at"] = item["at"]
        source = p["source"]
        if source not in latest or latest[source]["seq"] < p["seq"]:
            latest[source] = p
        if "school" in p and (p["school"] not in schools or schools[p["school"]]["seq"] < p["seq"]):
            schools[p["school"]] = p
    if len(schools) > batch[1]:
        raise ValueError("Too many schools")
    running = [p for p in latest.values() if p["state"] == "running"]
    current = max(running or latest.values(), key=lambda p: (p["at"], list(STAGES).index(p["source"])))
    view = dict(at=now, start=start, total=batch[1], stage=current["stage"], state=current["state"],
                heartbeat=current["at"])
    if running:
        view["heartbeat"] = min(p["at"] for p in running)
        for k in ("active", "backlog"):
            if all(k in p for p in running):
                view[k] = sum(p[k] for p in running)
    if "reason" in current:
        view["reason"] = current["reason"]
    for source in STAGES:
        if source in latest:
            p = latest[source]
            view.update(p["counts"])
            if "version" in p:
                view["version"] = p["version"][:8]
    if offline:
        if "pools" in view:
            view["completed"] = view["pools"]
        return view
    if last_publish:
        view["lastPublish"] = last_publish
    if last_done:
        view["lastDone"] = last_done
    for k in TERMINAL:
        view[k] = sum(p["result"] == k for p in schools.values())
    view["completed"] = sum(view[k] for k in TERMINAL)
    view["full"] = sum(p.get("people") == 16 for p in schools.values())
    view["partial"] = view["published"] - view["full"]
    view["people"] = sum(p.get("people", 0) for p in schools.values())
    if "withdrawn" not in view:
        view["withdrawn"] = sum(p["result"] == "withdrawn" for p in schools.values())
    tokens, quota = db.execute("""
        SELECT sum(json_extract(data,'$.tokens')),sum(json_extract(data,'$.quota'))
        FROM events WHERE module='alumni' AND kind='usage' AND at BETWEEN ? AND ?""",
        (now//3600*3600-23*3600, now)).fetchone()
    if tokens is not None:
        view["tokens24h"] = tokens
    if quota is not None:
        view["quota24h"] = quota
    if view["state"] == "done" and view["completed"] != view["total"]:
        view["state"] = "waiting"
    return view


def workflow(db, now):
    scan = sample(db, now, offline=True)
    batch = sample(db, now)
    if batch["state"] == "unconnected":
        return scan
    if scan["state"] != "unconnected":
        batch["offline"] = scan
    return batch


def attach(result, now, path, readonly):
    try:
        with readonly(path.resolve()) as db:
            flow = workflow(db, now)
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError):
        flow = {"state": "missing"}
    result["workflows"]["alumni"] = flow


if __name__ == "__main__":
    import argparse
    from contextlib import closing

    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--mode", choices=("preview", "outbox", "import"), default="preview")
    args = parser.parse_args()
    os.umask(0o077)
    if args.mode != "preview" and os.getenv("STATUS_ENABLED") != "1":
        parser.error("Status delivery disabled")
    if args.mode == "outbox":
        from backend.pipelines.outbox import enqueue
        print(ingest(args.file, enqueue=enqueue))
    else:
        preview = args.mode == "preview"
        target = ":memory:" if preview else Path(os.environ["STATUS_DB"]).resolve().as_uri()+"?mode=rw"
        with closing(sqlite3.connect(target, uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            count = ingest(args.file, db, preview=preview)
            view = workflow(db, int(time.time()))
        print(json.dumps(dict(simulation=preview, events=count, summary=view)))
