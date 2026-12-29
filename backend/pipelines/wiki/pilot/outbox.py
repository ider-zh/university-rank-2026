"""Build a sealed v1 outbox from a completed internal candidate batch."""
from datetime import datetime, timezone, timedelta
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import time

from backend.status.metrics import event
from backend.pipelines.wiki.pilot.status import wire
from backend.pipelines.wiki.pipeline import write_json
from backend.pipelines.wiki.validate import read_jsonl

CST = timezone(timedelta(hours=8))


def outputs(batch, changes):
    partitions = defaultdict(dict)
    for partition, key, action, timestamp in changes:
        day = datetime.fromtimestamp(timestamp, CST).date().isoformat()
        keys = partitions[day, partition, action]
        keys[key] = max(keys.get(key, 0), timestamp)
    for (day, partition, action), keys in sorted(partitions.items()):
        at = max(keys.values())
        yield event("wiki", "output", f"{day}:{batch}:{partition}:{action}",
                    at=at, action=action, count=len(keys))


def usage(call):
    data = call["tokens"]
    if call.get("retrieval") != "harness" and not call.get("historical") and all(type(data.get(k)) is int for k in ("input", "output")):
        return event("wiki", "usage", call["call_id"], at=call["ended_ms"]//1000,
                     tokens=data["input"] + data["output"])


def changes_since(root, batch):
    first = batch == "run-227-item95-20261218"
    folder = "five-v1" if first else os.environ.get("WIKI_PREVIOUS_BATCH", "")
    if not folder or Path(folder).name != folder or folder in (".", ".."):
        raise ValueError("specify the last verified candidate batch")
    prior = root.resolve().parent / folder
    if prior.resolve() == root.resolve():
        raise ValueError("cannot compare a batch to itself")
    if not first:
        proof = json.loads((prior/"result/proof.json").read_text(encoding="utf-8"))
        if (not proof["validated"]["ok"] or not proof["offline_replay"]
                or proof["manifest"]["run_id"] == batch):
            raise ValueError("unverified or reused baseline")
    result = []
    for partition, filename, legacy in (
            ("candidate-facts", "run/records.jsonl", "accept/records.jsonl"),
            ("candidate-tags", "result/tag-records.jsonl", "labels/tag-records.jsonl")):
        old = prior / (legacy if first else filename)
        path = root / filename
        facts = partition == "candidate-facts"
        if not first:
            expected = proof["manifest"]["records_sha256"] if facts else proof["tag_sha256"]
            if hashlib.sha256(old.read_bytes()).hexdigest() != expected:
                raise ValueError("baseline checksum mismatch")

        def index(source):
            rows = {}
            for record in read_jsonl(source):
                if facts and record["kind"] != "Observation":
                    continue
                key = record["id" if facts else "record_id"]
                if key in rows:
                    raise ValueError("duplicate candidate key")
                record.pop("recorded_at", None)
                rows[key] = record
            if not rows:
                raise ValueError("missing candidate data")
            return rows

        baseline = index(old)
        at = int(path.stat().st_mtime)
        for key, row in index(path).items():
            if key not in baseline:
                result.append((partition, key, "added", at))
            elif not first and row != baseline[key]:
                result.append((partition, key, "updated", at))
    return result


def seal(root=Path(".")):
    out = root/"status-outbox.jsonl"
    if out.exists():
        return
    def load(path):
        return json.loads((root/path).read_text(encoding="utf-8"))
    meta = load("result/proof.json")
    if not meta["validated"]["ok"] or not meta["offline_replay"] or meta["manifest"]["cloud_fallback"]:
        raise ValueError("unverified pilot")
    batch = meta["manifest"]["run_id"]
    events = read_jsonl(root/"heartbeat.jsonl")
    tasks = [json.loads(p.read_text()) for p in sorted((root/"tasks").glob("*.json"))]
    if len(tasks) != 62 or any(t["status"] not in ("failed", "completed") for t in tasks):
        raise ValueError("unfinished extraction")
    for t in tasks:
        at = int(datetime.fromisoformat(t["ended"].replace("Z", "+00:00")).timestamp())
        events.append(event("wiki", "task", f'{batch}:{t["qid"]}:{t["kind"]}', at=at,
                            ok=t["status"] == "completed"))
    calls = load("result/bindings.json")["calls"]
    # Usage belongs only to requests made within this batch's task window.
    starts = {(t["qid"], t["kind"]): int(datetime.fromisoformat(
        t["started"].replace("Z", "+00:00")).timestamp()) for t in tasks}
    active = [c for c in calls if not c.get("historical") and
              c["started_ms"]//1000 >= starts[c["qid"], c["kind"]]]
    events.extend(e for c in active if (e := usage(c)))
    changes = changes_since(root, batch)
    events.extend(outputs(batch, changes))
    if len({(e["kind"], e["id"]) for e in events}) != len(events):
        raise ValueError("duplicate logical event")
    raw = [wire(e, int(time.time())) for e in events]
    write_json(root/"result/status-summary.json", dict(
        version=1, events=dict(Counter(e["kind"] for e in events)), max_bytes=max(map(len,raw)),
        attempts=len(read_jsonl(root/"attempts.jsonl")), errors=dict(Counter(t["error"] for t in tasks if t["error"])),
        changes=dict(Counter(c[0] for c in changes)), calls_reused=len(calls)-len(active),
        tokens=sum(e.get("tokens", 0) for e in events), start=min(t["started"] for t in tasks),
        end=max(t["ended"] for t in tasks), heartbeat_times=[e["at"] for e in events if e["kind"] == "heartbeat"]))
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(b"\n".join(raw)+b"\n")
    tmp.replace(out)


if __name__ == "__main__":
    seal()
