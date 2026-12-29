"""UniRank v1. Send JSON lines over a trusted SSH channel or import locally."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time


def event(module, kind, stable_id, *, at=None, **values):
    return dict(v=1, module=module, kind=kind,
                id=hashlib.sha256(str(stable_id).encode()).hexdigest(),
                at=int(time.time()) if at is None else at, **values)


def validate(e, now):
    modules = json.loads(Path(__file__).with_name("modules.json").read_bytes())
    fields = {"heartbeat": {"backlog", "active"}, "task": {"ok"},
              "usage": {"tokens"}, "output": {"action"}}
    kind = e["kind"]
    if kind == "usage" and e["module"] == "alumni" and "quota" in e:
        fields[kind].add("quota")
    if kind == "progress" and e["module"] == "alumni":
        if __package__:
            from .alumni import validate_progress
        else:
            from alumni import validate_progress
        validate_progress(e)
        fields[kind] = {"progress"}
    if kind == "output" and "count" in e:
        fields[kind].add("count")
        if type(e["count"]) is not int or not 1 <= e["count"] <= 1000000:
            raise ValueError()
    if (modules[e["module"]]["mode"] != "events"
            or set(e) != {"v", "module", "kind", "id", "at"} | fields[kind]
            or type(e["v"]) is not int or e["v"] != 1
            or type(e["at"]) is not int or not 1 <= e["at"] <= now
            or not isinstance(e["id"], str) or len(e["id"]) != 64
            or not set(e["id"]) <= set("0123456789abcdef")):
        raise ValueError()
    for k in fields[kind]:
        x = e[k]
        if k == "progress":
            continue
        if k == "ok":
            if type(x) is not bool:
                raise ValueError()
        elif k == "action":
            if x not in ("added", "updated"):
                raise ValueError()
        elif type(x) is not int or not 0 <= x <= (10**12-1 if k == "quota" else 10**9):
            raise ValueError()


def record(db, e, now=None):
    validate(e, int(time.time()) if now is None else now)
    db.execute("""CREATE TABLE IF NOT EXISTS events(
        module TEXT, kind TEXT, id TEXT, at INTEGER, data TEXT,
        PRIMARY KEY(module,kind,id))""")
    db.execute("CREATE INDEX IF NOT EXISTS recent ON events(module,kind,at)")
    return db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?)",
                      (e["module"], e["kind"], e["id"], e["at"],
                       json.dumps(e, separators=(",", ":")))).rowcount


def verify(db, item):
    row = db.execute("SELECT data FROM events WHERE module=? AND kind=? AND id=?",
                     (item["module"], item["kind"], item["id"])).fetchone()
    if not row or json.loads(row[0]) != item:
        raise ValueError("Event mismatch")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        raw = sys.stdin.buffer.read(1025)
        if len(raw) > 1024:
            raise ValueError()
        path = Path(os.environ.get("STATUS_DB", Path.home()/".local/share/unirank-status/events.db"))
        item = json.loads(raw)
        if sys.argv[1:] == ["--verify"]:
            validate(item, int(time.time()))
            with sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True) as conn:
                verify(conn, item)
                print("verified")
        elif len(sys.argv) == 1:
            with sqlite3.connect(path) as conn:
                inserted = record(conn, item)
                if not inserted:
                    verify(conn, item)
            print("accepted" if inserted else "duplicate")
        else:
            raise ValueError()
    except Exception:
        sys.exit("Rejected metric")
