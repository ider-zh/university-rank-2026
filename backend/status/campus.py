"""Campus gallery snapshot sampler.

Read-only local inventory of reviewed campus photographs from the campus
jsonl state. Only counts and timestamps leave the state directory; image
captions, model output and source detail stay private. Mirrors the shared
status contract snapshot mode for the `campus` module.
"""
import datetime
import hashlib
import json
from pathlib import Path

# jsonl logs owned by the campus pipeline, in review order.
LOG_NAMES = ("gallery", "restored", "verified", "ratings")


def midnight(now):
    return (now + 28800) // 86400 * 86400 - 28800


def _digest(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()


def inventory(records, now):
    """Aggregate validated records into a snapshot inventory.

    `records` are mappings with `sha256`, `result` and `started`/`ms`
    timestamps. A new baseline never turns existing records into additions.
    """
    revisions = {}
    for rec in records:
        digest_key = rec.get("sha256")
        result = rec.get("result")
        if not digest_key or not result or "started" not in rec:
            continue
        try:
            done = int(datetime.datetime.fromisoformat(rec["started"]).timestamp()) \
                + int(rec.get("ms", 0)) // 1000
        except (ValueError, TypeError, OverflowError):
            continue
        revisions.setdefault(digest_key, {})
        revision = _digest(result)
        revisions[digest_key][revision] = min(done, revisions[digest_key].get(revision, done))

    if not revisions:
        return {"start": None, "last": None, "total": 0, "added": 0, "updated": 0}
    history = [sorted(revs.values()) for revs in revisions.values()]
    day = midnight(now)
    return {
        "start": min(h[0] for h in history),
        "last": max(h[-1] for h in history),
        "total": len(history),
        "added": sum(h[0] >= day for h in history),
        "updated": sum(len(h) > 1 and h[-1] >= day for h in history),
    }


def collect(directory, now=None):
    """Read campus jsonl logs under `directory` and return the snapshot."""
    if now is None:
        now = int(datetime.datetime.now().timestamp())
    directory = Path(directory)
    records = []
    for name in LOG_NAMES:
        path = directory / (name + ".jsonl")
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return dict({"at": now}, **inventory(records, now))
