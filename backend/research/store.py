"""SQLite is authoritative. QID directories are regenerable projections."""
from contextlib import contextmanager, nullcontext
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from backend.status import metrics
from .reconciliation import outcome, pending, SENT, UNKNOWN
from .tools import check_url, Fault, MAX_BYTES, ROLES

CATALOG = Path(__file__).resolve().parents[2] / "data/gaokao-cn/inventory-229/gaokao_links_refactored_2025.csv"


def catalog(path=CATALOG):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as rows:
        for row in csv.DictReader(rows):
            if re.fullmatch(r"Q[1-9][0-9]*", row["qid"]) and row["title"]:
                result.setdefault(row["qid"], set()).add(row["title"].strip())
    return result


def encode(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data if isinstance(data, bytes) else encode(data).encode()).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid.uuid4().hex)
    tmp.write_bytes(data)
    os.replace(tmp, path)


def validate(row, role):
    if (set(row) != {"qid", "name", "metric", "year", "value", "unit", "scope", "evidence"}
            or row["metric"] not in ROLES[role]["metrics"]
            or type(row["year"]) is not int or not 1900 <= row["year"] <= 2100
            or not isinstance(row["value"], str)
            or not re.fullmatch(r"(?:0|[1-9][0-9]{0,17})(?:\.[0-9]{1,6})?", row["value"])
            or not isinstance(row["name"], str) or len(row["name"]) > 160
            or not isinstance(row["scope"], str) or not 1 <= len(row["scope"]) <= 256
            or (row["qid"] is not None and not re.fullmatch(r"Q[1-9][0-9]*", row["qid"]))):
        raise Fault("invalid-fact")
    units = ["分"] if row["metric"] == "admission_cutoff" else ["元", "万元", "亿元"]
    if row["unit"] not in units:
        raise Fault("invalid-unit")
    ev = row["evidence"]
    if (set(ev) != {"url", "sha256", "pages", "locator"}
            or not re.fullmatch("[a-f0-9]{64}", ev["sha256"])
            or not isinstance(ev["pages"], list) or len(ev["pages"]) > 40
            or any(type(i) is not int or i <= 0 for i in ev["pages"])
            or not isinstance(ev["locator"], str) or not 1 <= len(ev["locator"]) <= 300):
        raise Fault("invalid-evidence")
    check_url(ev["url"])


class Store:
    def __init__(self, root, schools):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.schools = schools
        self.path = self.root / "research.db"
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS tasks(
          id TEXT PRIMARY KEY, spec TEXT, token TEXT, expires INTEGER, attempts INTEGER, result TEXT);
        CREATE TABLE IF NOT EXISTS facts(
          id TEXT PRIMARY KEY, qid TEXT, series TEXT, version INTEGER, source TEXT,
          payload TEXT, created INTEGER, UNIQUE(series,version));
        CREATE TABLE IF NOT EXISTS inbox(
          id TEXT PRIMARY KEY, payload TEXT, matches TEXT, status TEXT, fact_id TEXT, source TEXT);
        CREATE TABLE IF NOT EXISTS outbox(
          kind TEXT, id TEXT, payload TEXT, PRIMARY KEY(kind,id));
        """)

    @contextmanager
    def write(self):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def raw(self, data):
        if not 0 < len(data) <= MAX_BYTES:
            raise Fault("size")
        sha = digest(data)
        path = self.root / "raw" / sha
        if not path.exists():
            atomic(path, data)
        elif digest(path.read_bytes()) != sha:
            raise Fault("corrupt-raw")
        return sha

    def event(self, kind, key, **fields):
        item = metrics.event("research", kind, key, **fields)
        metrics.validate(item, int(time.time()))
        self.db.execute("INSERT OR IGNORE INTO outbox VALUES(?,?,?)",
                        (kind, item["id"], encode(item)))

    def heartbeat(self):
        now = int(time.time())
        with self.write():
            active, queued = self.db.execute(
                "SELECT count(*) FILTER(WHERE expires>?), count(*) FILTER(WHERE result IS NULL AND expires<=?) "
                "FROM tasks WHERE result IS NULL OR json_extract(result,'$.state')=?", (now, now, SENT)).fetchone()
            inbox = self.db.execute("SELECT count(*) FROM inbox WHERE fact_id IS NULL").fetchone()[0]
            self.event("heartbeat", now, at=now, active=active,
                       backlog=queued + inbox + sum(1 for _ in pending(self.db, now)))

    def claim(self, spec, lease=600):
        key = digest(spec)
        token = uuid.uuid4().hex
        with self.write():
            now = int(time.time())
            self.db.execute("INSERT OR IGNORE INTO tasks VALUES(?,?,NULL,0,0,NULL)", (key, encode(spec)))
            row = self.db.execute("SELECT * FROM tasks WHERE id=?", (key,)).fetchone()
            if row["expires"] > now:
                raise Fault("busy")
            if row["result"]:
                return key, None, outcome(key, json.loads(row["result"]))
            self.db.execute("UPDATE tasks SET token=?,expires=?,attempts=attempts+1 WHERE id=?",
                            (token, now + lease, key))
        return key, token, None

    def dispatch(self, key, token):
        """Fence the inference boundary before starting the CLI, including hard crashes."""
        with self.write():
            now = int(time.time())
            marker = encode(dict(state=SENT, dispatch_at=now))
            if not self.db.execute(
                    "UPDATE tasks SET result=? WHERE id=? AND token=? AND expires>? AND result IS NULL",
                    (marker, key, token, now)).rowcount:
                raise Fault("lease-lost")

    def finish(self, key, token, result, rows=(), usage=None):
        # Inbox batches must commit their rows and lease check in one transaction.
        with nullcontext() if self.db.in_transaction else self.write():
            lease = self.db.execute(
                "SELECT result FROM tasks WHERE id=? AND token=? AND expires>? "
                "AND (result IS NULL OR json_extract(result,'$.state')=?)",
                (key, token, int(time.time()), SENT)).fetchone()
            if not lease:
                raise Fault("lease-lost")
            if lease[0]:
                result = dict(result, dispatch_at=json.loads(lease[0])["dispatch_at"])
            result = outcome(key, result)
            ids = set(result.get("candidates", []))
            for row, source in rows:
                if source == "news":
                    identity = self.receive(row, "public", source)["fact_id"]
                    if identity:
                        ids.add(identity)
                else:
                    ids.add(self.submit(row, source, "budget"))
            result = dict(result, candidates=sorted(ids))
            self.db.execute("UPDATE tasks SET result=?,token=NULL,expires=0 WHERE id=?", (encode(result), key))
            if usage is not None:
                self.event("usage", token, tokens=usage)
            if result["state"] != UNKNOWN:
                self.event("task", key, ok=result["state"] != "error")
        return result

    def submit(self, row, source, role):
        """Single internal write boundary. Only the PDF verifier supplies 'official'."""
        validate(row, role)
        qid = row["qid"]
        if qid not in self.schools or (row["name"] and row["name"] not in self.schools[qid]):
            raise Fault("identity")
        if source == "official" and (row["metric"] != "budget_total" or row["unit"] != "万元"
                                     or not row["evidence"]["pages"]):
            raise Fault("official-contract")
        identity = digest([source, row])
        series = digest([qid, source, row["metric"], row["year"], row["scope"]])
        version = self.db.execute("SELECT coalesce(max(version),0)+1 FROM facts WHERE series=?",
                                  (series,)).fetchone()[0]
        if self.db.execute("INSERT OR IGNORE INTO facts VALUES(?,?,?,?,?,?,?)",
                           (identity, qid, series, version, source, encode(row), int(time.time()))).rowcount:
            self.event("output", identity, action="added" if version == 1 else "updated")
        return identity

    def receive(self, row, role="public", source="import"):
        """Call in write(). A supplied conflicting QID is never silently reassigned."""
        validate(row, role)
        key = digest([source, row])
        previous = self.db.execute("SELECT status,fact_id FROM inbox WHERE id=?", (key,)).fetchone()
        if previous:
            return dict(previous)
        qid, name = row["qid"], row["name"]
        matches = sorted(q for q, names in self.schools.items() if name in names)
        status = "unmatched"
        if qid is not None:
            status = "matched" if qid in self.schools and (not name or qid in matches) else "conflict"
        elif len(matches) == 1:
            qid, status = matches[0], "matched"
        elif matches:
            status = "ambiguous"
        fact = self.submit(dict(row, qid=qid), source, role) if status == "matched" else None
        self.db.execute("INSERT INTO inbox VALUES(?,?,?,?,?,?)",
                        (key, encode(row), encode(matches), status, fact, source))
        return dict(status=status, fact_id=fact)

    def facts(self, qid):
        for item in self.db.execute("SELECT * FROM facts WHERE qid=? ORDER BY rowid", (qid,)):
            yield dict(json.loads(item["payload"]), id=item["id"], version=item["version"],
                       source=item["source"], created=item["created"], schema=1, state="candidate")

    def resolve(self, item, qid):
        """Manual disambiguation can only choose a pre-existing exact match."""
        with self.write():
            pending = self.db.execute("SELECT * FROM inbox WHERE id=?", (item,)).fetchone()
            if (not pending or pending["status"] != "ambiguous"
                    or qid not in json.loads(pending["matches"])):
                raise Fault("invalid-resolution")
            row = dict(json.loads(pending["payload"]), qid=qid)
            identity = self.submit(row, pending["source"], "public")
            self.db.execute("UPDATE inbox SET fact_id=?,status='resolved' WHERE id=?", (identity, item))
        self.project()
        return dict(state="resolved", fact_id=identity)

    def memory(self, qid):
        # Project only typed values from verified documents. Never replay text, URLs or model output.
        latest = {}
        for row in self.facts(qid):
            if row["source"] == "official":
                ev = row["evidence"]
                latest[row["year"]] = dict(year=row["year"], value=row["value"], unit=row["unit"],
                                           metric=row["metric"], version=row["version"],
                                           ref=row["id"], document=ev["sha256"], pages=ev["pages"])
        return [latest[y] for y in sorted(latest, reverse=True)[:8]]

    def project(self, primary=None):
        with self.write():
            schools = {x[0] for x in self.db.execute("SELECT DISTINCT qid FROM facts")}
            if primary:
                schools.add(primary)
            for qid in schools:
                if not re.fullmatch(r"Q[1-9][0-9]*", qid):
                    raise Fault("identity")
                path = self.root / "schools" / qid
                atomic(path / "candidates.json", encode(list(self.facts(qid))).encode())
                atomic(path / "memory.json", encode(self.memory(qid)).encode())
            queue = [dict(id=r["id"], row=json.loads(r["payload"]), matches=json.loads(r["matches"]),
                          reason=r["status"]) for r in self.db.execute("SELECT * FROM inbox WHERE fact_id IS NULL")]
            atomic(self.root / "review.json", encode(queue).encode())
