"""Send only the migrated aggregate. The existing 227 collector remains the sole publisher."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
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
    with tempfile.TemporaryDirectory(dir=public.parent) as tmp:
        stage = Path(tmp)
        collect.save_snapshot(stage / "snapshot.json", doc, labels)
        publish(stage, public)


def receive(data, inbox):
    validate_delta(data)
    require(-5 <= time.time() - data["wiki"]["at"] <= 120, "stale transfer")
    if inbox.exists():
        require(json.loads(inbox.read_bytes())["wiki"]["at"] <= data["wiki"]["at"], "old transfer")
    with tempfile.TemporaryDirectory(dir=inbox.parent) as tmp:
        stage = Path(tmp) / "snapshot.json"
        stage.write_text(json.dumps(data, allow_nan=False))
        validate_delta(json.loads(stage.read_bytes()))
        stage.replace(inbox)


def main(argv=None):
    p = argparse.ArgumentParser()
    mode(p)
    action = p.add_mutually_exclusive_group()
    action.add_argument("--receive", action="store_true")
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
    elif args.receive:
        data = json.loads(sys.stdin.buffer.read(65537))
        validate_delta(data)
        if args.apply:
            receive(data, direct(args.inbox))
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
