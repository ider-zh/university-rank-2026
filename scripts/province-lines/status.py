"""Build UniRank status v1 events for the province-line index job.

The receiving contract is `unirank-status/backend/status/metrics.py`: one JSON
object per line, at most 1024 bytes, exact field sets, stable ids, Beijing-day
buckets. Nothing is sent unless STATUS_ENABLED=1 and STATUS_CMD is set, so a dry
run here never touches production.

    python scripts/province-lines/status.py --db .cache/province-lines.sqlite3 \
        --batch gaokao-cn-20261219 --run-id index-2026 --ok --out .cache/status-2026.jsonl

    $env:STATUS_ENABLED=1; $env:STATUS_CMD="ssh status-host python3 ~/project/unirank-status/metrics.py"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time

MODULE = "gaokao"
MAX_BYTES = 1024
CST = 8 * 3600


def event(kind: str, stable_id: str, *, at: int, **values) -> dict:
    return dict(v=1, module=MODULE, kind=kind,
                id=hashlib.sha256(str(stable_id).encode()).hexdigest(),
                at=int(at), **values)


def beijing_day(ts: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts + CST))


def validate(e: dict, now: int) -> None:
    fields = {"heartbeat": {"backlog", "active"}, "task": {"ok"}, "output": {"action"}}
    kind = e["kind"]
    if kind == "output" and "count" in e:
        fields[kind] = fields[kind] | {"count"}
        if type(e["count"]) is not int or not 1 <= e["count"] <= 1000000:
            raise ValueError("count out of range")
    expected = {"v", "module", "kind", "id", "at"} | fields[kind]
    if set(e) != expected:
        raise ValueError(f"unexpected fields: {sorted(set(e) ^ expected)}")
    if e["v"] != 1 or type(e["at"]) is not int or not 1 <= e["at"] <= now:
        raise ValueError("bad v/at")
    if not (isinstance(e["id"], str) and len(e["id"]) == 64
            and set(e["id"]) <= set("0123456789abcdef")):
        raise ValueError("bad id")
    for key in fields[kind]:
        if key == "ok" and type(e[key]) is not bool:
            raise ValueError("ok must be bool")
        if key == "action" and e[key] not in ("added", "updated"):
            raise ValueError("bad action")
        if key in ("active", "backlog", "count") and (
                type(e[key]) is not int or not 0 <= e[key] <= 10**9):
            raise ValueError(f"bad {key}")


def build(db: str, batch: str, run_id: str, ok: bool, at: int | None = None) -> list[dict]:
    now = int(time.time()) if at is None else at
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    provinces = con.execute(
        "SELECT admission_province_id, count(*) FROM line GROUP BY admission_province_id "
        "ORDER BY admission_province_id").fetchall()
    total = con.execute("SELECT count(*) FROM line").fetchone()[0]
    day = beijing_day(now)

    events = [event("heartbeat", f"{now // 30}", at=now, active=0, backlog=0),
              event("task", f"{batch}:{run_id}", at=now, ok=bool(ok))]
    for pid, count in provinces:
        # One output event per province per day: a re-run the same day reuses the id
        # and is counted as duplicate, never as a second batch of rows.
        events.append(event("output", f"{day}:{batch}:{pid}:added",
                            at=now, action="added", count=min(count, 10**6)))
    return events, total


def send(events: list[dict]) -> list[str]:
    cmd = os.environ.get("STATUS_CMD", "")
    if os.environ.get("STATUS_ENABLED") != "1" or not cmd:
        return ["skipped (STATUS_ENABLED/STATUS_CMD not set)"] * len(events)
    out = []
    for e in events:
        raw = json.dumps(e, ensure_ascii=False, separators=(",", ":"))
        if len(raw.encode("utf-8")) > MAX_BYTES:
            out.append("too large")
            continue
        res = subprocess.run(cmd, input=raw, text=True, capture_output=True, timeout=10, shell=True)
        out.append((res.stdout or res.stderr).strip() or f"exit {res.returncode}")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--batch", default="gaokao-cn-20261219")
    ap.add_argument("--run-id", default="index-2026")
    ap.add_argument("--ok", action="store_true")
    ap.add_argument("--at", type=int, default=None)
    ap.add_argument("--out", default=None, help="write JSONL for review")
    ap.add_argument("--send", action="store_true")
    args = ap.parse_args()

    events, total = build(args.db, args.batch, args.run_id, args.ok, args.at)
    now = int(time.time())
    for e in events:
        validate(e, now)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            for e in events:
                fh.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n")
    result = send(events) if args.send else ["dry-run"] * len(events)
    print(json.dumps({"events": len(events), "rows": total, "sent": result[:3]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
