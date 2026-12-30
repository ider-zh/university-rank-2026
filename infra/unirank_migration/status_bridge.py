"""Send only the migrated aggregate. The existing 227 collector remains the sole publisher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

from .common import direct, environment, mode, require

STATE = Path.home() / ".local/share/unirank-status"
INBOX = STATE / "wiki-229.json"
LABELS = {"news": "news-labels.json", "collection": "collection-labels.json"}
REQUIRED = """news translation slots photos news-aggregate wiki pipeline gaokao profiles profile-api
alumni alumni-storage social-media social-accounts video catalog model api collector translator
workflows discovery collections""".split()


def full_queue(db, now, active):
    # 227 ranked() accepts a global view only for the actual 41,486-job universe.
    from backend.status.workflows import history

    counts = dict(db.execute("SELECT state,count(*) FROM jobs GROUP BY state"))
    pools = dict(db.execute("SELECT pool,count(*) FROM jobs GROUP BY pool"))
    total = sum(counts.values())
    require(total == 41486 and set(counts) <= {"running", "queued", "value", "empty", "no_page",
                                             "structure", "held", "failed"}, "global queue scope")
    running = counts.get("running", 0) if active else 0
    pending = counts.get("queued", 0) + counts.get("running", 0)
    done = [t for t, in db.execute("SELECT at FROM jobs WHERE origin='full' "
                                   "AND state NOT IN ('queued','running') AND at IS NOT NULL")]
    state = "complete" if not pending else "stopped" if not active else "running" if running else "queued"
    result = dict(at=now, state=state, total=total, completed=total-pending, backlog=pending-running,
                  active=running, hours=history(done, now), progressAt=max(done, default=None),
                  mainPool=pools.get("main", 0), medicalPool=pools.get("medical", 0),
                  noSite=db.execute("SELECT count(*) FROM jobs WHERE site=0").fetchone()[0])
    for key, status in dict(failed="failed", withValues="value", empty="empty", noPage="no_page",
                            held="held", structured="structure").items():
        result[key] = counts.get(status, 0)
    calls, metered, spent = db.execute("SELECT count(*),count(input+output),sum(input+output) FROM calls").fetchone()
    result.update(allCalls=calls, allMeteredCalls=metered)
    if metered == calls:
        result["allTokens"] = spent or 0
    start = (now // 3600 - 23) * 3600
    bins = [0] * 24
    calls = metered = 0
    for at, tokens in db.execute("SELECT coalesce(ended,started),input+output FROM calls "
                                 "WHERE coalesce(ended,started) BETWEEN ? AND ?", (start, now)):
        calls += 1
        index = (at - start) // 3600
        if tokens is None:
            bins[index] = None
        else:
            metered += 1
            if bins[index] is not None:
                bins[index] += tokens
    result.update(calls=calls, meteredCalls=metered, tokenHours=bins)
    return result


def sample(events, queue, refresh, rosters, now):
    from backend.status import collect, research_monitor, workflows

    with environment(STATUS_DB=direct(events), STATUS_REFRESH_DIR=direct(refresh),
                     UNIRANK_ROSTER_ROOT=direct(rosters)):
        require(events.is_file(), "missing events")
        wiki = dict(collect.module("wiki", now), at=now)
        with collect.readonly(direct(queue)) as db:
            rank = full_queue(db, now, workflows.active("unirank-ranking-full.service") == "active")
        flow = research_monitor.refresh(now, collect.readonly, workflows.ROOT,
                                        workflows.active("unirank-wiki-extract.service"))
        return dict(wiki=wiki, ranking=rank, refresh=dict(flow, at=now))


def validate_delta(data):
    require(set(data) == {"wiki", "ranking", "refresh"}, "unexpected bridge keys")
    for key, row in data.items():
        require(isinstance(row, dict) and type(row.get("at")) is int, key)
        if key == "wiki":
            require(set(row) <= set("at state start last tasks ok tokens added updated heartbeat active backlog".split()),
                    "unknown metric")
            require(all(k == "state" and v == "pending" or v is None or type(v) is int and 0 <= v < 2**53
                        for k, v in row.items()), "invalid metrics")
        else:
            require(row["state"] in {"running", "queued", "idle", "attention", "complete", "stopped"},
                    "workflow state")
            require(all(type(row[k]) is int and row[k] >= 0 for k in
                        ("total", "active", "backlog", "completed", "failed")), "workflow counters")
            require(row["total"] == row["active"] + row["backlog"] + row["completed"]
                    + row.get("unstarted", 0), "workflow total")
    require(data["ranking"]["total"] == 41486, "unsupported ranking scope")
    refresh = data["refresh"]
    require(refresh["completed"] == refresh["succeeded"] + refresh["failed"] + refresh["reused"]
            and refresh["dead"] <= refresh["failed"] and refresh["total"] <= refresh["approved"]
            and refresh["lastScanAt"] <= refresh["at"] + 5, "refresh counters")
    require(len({v["at"] for v in data.values()}) == 1, "mixed snapshots")


def validate_news(data):
    required = {"at", "news_discovery"}
    optional = {"news_slots", "workflow", "workers", "translation_slots", "aggregate_active"}
    require(isinstance(data, dict) and required <= data.keys() <= required | optional, "news keys")

    def number(n):
        return type(n) is int and 0 <= n < 2**53

    def counters(row, fields, nullable=()):
        require(isinstance(row, dict) and set(row) == set(fields.split()) and
                all(number(n) or (n is None and k in nullable) for k, n in row.items()), "news counters")

    require(number(data["at"]), "news timestamp")
    counters(data["news_discovery"], "tasks backlog ok anomalies heartbeat last", {"heartbeat", "last"})
    if "news_slots" in data:
        counters(data["news_slots"], "active")
    if "workers" in data:
        counters(data["workers"], "collector translator")
        require(max(data["workers"].values()) <= 1, "worker state")
    if "aggregate_active" in data:
        require(number(data["aggregate_active"]) and data["aggregate_active"] <= 1, "aggregate state")
    if "translation_slots" in data:
        slots = data["translation_slots"]
        require("workers" in data and "news_slots" in data and isinstance(slots, list)
                and len(slots) <= min(128, data["news_slots"]["active"])
                and all(k in ("title", "summary") for k in slots), "translation slots")
    if "workflow" not in data:
        return
    flow = data["workflow"]
    fields = "total completed sources failed coverageAt backlog retries active calls meteredCalls tokens"
    groups = {"current": ("running",), "queued": ("queued",),
              "recent": ("done", "failed", "quarantined", "deferred", "interrupted")}
    require(isinstance(flow, dict) and set(flow) == set(fields.split()) | groups.keys() |
            {"state", "hours", "tokenHours"} and
            flow["state"] in ("running", "stopped", "queued", "backoff", "idle"), "discovery workflow")
    counters({k: flow[k] for k in fields.split()}, fields, {"tokens"})
    for key in ("hours", "tokenHours"):
        bins = flow[key]
        require(isinstance(bins, list) and len(bins) == 24 and
                all(number(v) or (key == "tokenHours" and v is None) for v in bins), "hour bins")
    for name, results in groups.items():
        rows = flow[name]
        live = name == "current"
        require(isinstance(rows, list) and len(rows) <= (128 if live else 3), "task count")
        for row in rows:
            require(isinstance(row, dict) and set(row) == ({"school", "at", "result", "until"} if live
                    else {"school", "at", "result"}) and isinstance(row["school"], str)
                    and re.fullmatch(r"Q[1-9]\d{0,15}", row["school"], re.ASCII)
                    and row["result"] in results and (row["at"] is None if name == "queued" else number(row["at"]))
                    and (not live or number(row["until"])), "discovery task")
    require(flow["active"] == len(flow["current"]) and flow["meteredCalls"] <= flow["calls"]
            and max(flow["completed"], flow["sources"]) <= flow["total"], "discovery totals")


def merge_news(doc, labels, data, collect):
    at = data["at"]
    doc["discovery"] = dict(data["news_discovery"], at=at)
    if "news_slots" in data:
        doc["slots"] = dict(data["news_slots"], at=at)
    for name, running in data.get("workers", {}).items():
        doc[name] = dict(at=at, running=running)
    if "aggregate_active" in data and "heartbeat" in doc["news-aggregate"]:
        aggregate = doc["news-aggregate"]
        aggregate["active"] = data["aggregate_active"]
        aggregate["heartbeat"] = min(aggregate["heartbeat"], at)
    if "workflow" in data:
        flow = doc["workflows"]["discovery"] = dict(data["workflow"], at=at)
        try:
            with collect.readonly(collect.NEWS / "discovery.sqlite") as db:
                for item in flow["current"] + flow["queued"] + flow["recent"]:
                    qid = item["school"]
                    row = db.execute("SELECT zh,en FROM discovery_roster WHERE qid=?", (qid,)).fetchone()
                    if row:
                        labels[qid] = list(row)
        except sqlite3.Error:
            print("news labels unavailable", file=sys.stderr)
    tr = doc["workflows"]["translation"]
    if "translation_slots" in data and "enqueued" in tr:
        current = [dict(kind=k, result="running") for k in data["translation_slots"]]
        tr.update(current=current, active=len(current), at=at,
                  state="stopped" if not doc["translator"]["running"] else "running" if current else
                  "queued" if tr["enqueued"] else "backoff" if tr["retries"] else
                  "attention" if tr["failed"] or tr["reviewTotal"] else "idle")


def validate_public(folder):
    snapshot = json.loads(direct(folder / "snapshot.json").read_bytes())
    require(all(isinstance(snapshot.get(k), dict) for k in REQUIRED), "public fields")
    require(all(isinstance(snapshot["workflows"].get(k), dict) for k in
                ("ranking", "research", "refresh", "profile", "website", "translation",
                 "discovery", "campus", "cohorts")), "workflows")
    static = direct(folder / "workflow-labels.json")
    if static.exists():
        require(isinstance(json.loads(static.read_bytes()), dict), "workflow labels")
    for key, name in LABELS.items():
        digest = snapshot.get(key + "LabelsHash")
        if digest is not None:
            raw = direct(folder / name).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == digest and isinstance(json.loads(raw), dict),
                    "label mismatch")
    return snapshot


def publish(stage, public):
    # Never replace a container bind mount. Commit snapshot last, with hash-bound sidecars.
    doc = validate_public(stage)
    names = [n for k, n in LABELS.items() if k + "LabelsHash" in doc] + ["snapshot.json"]
    backups = {}
    created = []
    try:
        for name in names:
            target = direct(public / name)
            if target.exists():
                backup = stage / ("old-" + name)
                os.link(target, backup)
                backups[target] = backup
            else:
                created.append(target)
            (stage / name).replace(target)
    except BaseException:
        for target, backup in backups.items():
            if not target.samefile(backup):
                backup.replace(target)
        for target in created:
            target.unlink(missing_ok=True)
        raise


def collect_227(inbox, public, now):
    import collect

    delta = json.loads(direct(inbox).read_bytes()) if inbox.exists() else None
    if delta:
        validate_delta(delta)
    labels = {}
    doc = collect.snapshot(now, labels)
    if delta:
        doc["wiki"] = delta["wiki"]
        for key in ("ranking", "refresh"):
            doc["workflows"][key] = delta[key]
    news = inbox.with_name("news-229.json")
    if news.exists():
        try:
            data = json.loads(direct(news).read_bytes())
            validate_news(data)
        except (ValueError, OSError):
            print("invalid news inbox", file=sys.stderr)
        else:
            merge_news(doc, labels, data, collect)
    with tempfile.TemporaryDirectory(dir=public.parent) as tmp:
        stage = Path(tmp)
        collect.save_snapshot(stage / "snapshot.json", doc, labels)
        publish(stage, public)


def receive(data, inbox, news=False):
    validate = validate_news if news else validate_delta

    def stamp(item):
        return item["at"] if news else item["wiki"]["at"]

    validate(data)
    require(-5 <= time.time() - stamp(data) <= 120, "stale transfer")
    if inbox.exists():
        require(stamp(json.loads(inbox.read_bytes())) <= stamp(data), "old transfer")
    with tempfile.TemporaryDirectory(dir=inbox.parent) as tmp:
        stage = Path(tmp) / "snapshot.json"
        stage.write_text(json.dumps(data, allow_nan=False))
        validate(json.loads(stage.read_bytes()))
        stage.replace(inbox)


def main(argv=None):
    p = argparse.ArgumentParser()
    mode(p)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--receive", action="store_true")
    action.add_argument("--receive-news", action="store_true")
    action.add_argument("--collector", type=Path)
    action.add_argument("--source-public", type=Path)
    p.add_argument("--target-public", type=Path, default=STATE / "public")
    p.add_argument("--inbox", type=Path, default=INBOX)
    p.add_argument("--events", type=Path, default=STATE / "events.db")
    p.add_argument("--queue-db", type=Path)
    p.add_argument("--refresh", type=Path)
    p.add_argument("--rosters", type=Path, default=Path.home() / ".local/share/unirank/rosters")
    args = p.parse_args(argv)
    os.umask(0o077)
    now = int(time.time())
    if args.collector:
        sys.path.insert(0, str(direct(args.collector)))
        if args.apply:
            collect_227(args.inbox, direct(args.target_public), now)
        else:
            validate_delta(json.loads(args.inbox.read_bytes()))
            news = args.inbox.with_name("news-229.json")
            if news.exists():
                validate_news(json.loads(direct(news).read_bytes()))
            validate_public(args.target_public)
    elif args.source_public:
        src = direct(args.source_public)
        doc = validate_public(src)
        if args.apply:
            dst = direct(args.target_public)
            with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
                stage = Path(tmp)
                for name in ["snapshot.json", *LABELS.values()]:
                    if (src / name).exists():
                        shutil.copyfile(direct(src / name), stage / name)
                publish(stage, dst)
        print(json.dumps(sorted(doc)))
    elif args.receive or args.receive_news:
        raw = sys.stdin.buffer.read(65537)
        require(len(raw) <= 65536, "oversized transfer")
        data = json.loads(raw)
        if args.receive_news:
            validate_news(data)
            if args.inbox == INBOX:
                args.inbox = INBOX.with_name("news-229.json")
            require(args.inbox.name == "news-229.json", "news inbox")
        else:
            validate_delta(data)
            require(args.inbox.name != "news-229.json", "wiki inbox")
        if args.apply:
            receive(data, direct(args.inbox), args.receive_news)
    else:
        require(args.queue_db and args.refresh, "missing queue or refresh")
        data = sample(args.events, args.queue_db, args.refresh, args.rosters, now)
        validate_delta(data)
        if args.apply:
            subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "ider@192.168.1.227",
                            "cd ~/project/unirank-migration && python3 -B -m "
                            "infra.unirank_migration.status_bridge --receive --apply"],
                           input=json.dumps(data, allow_nan=False).encode(), timeout=12, check=True)
        print(json.dumps({k: v["at"] for k, v in data.items()}))


if __name__ == "__main__":
    main()
