"""Host-wide execution claims and gateway accounting. Workflow ledgers own the outputs."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import os
from pathlib import Path
import re
import sqlite3
import uuid

from .receipts import checked_meter, decode, digest, encode, now, require

USAGE_MODULES = {
    "wiki-global": "wiki", "wiki-refresh": "wiki", "profiles": "profiles", "research": "research",
    "publication": "publication", "alumni": "alumni",
}


def index_path(root, *, live=False):
    configured = os.getenv("UNIRANK_MODEL_INDEX")
    require(configured or not live, "shared model index required")
    path = Path(configured) if configured else Path(root).absolute() / "model-index.sqlite"
    require(path.is_absolute() and path == path.resolve(), "invalid index path")
    return path


def _create(db):
    db.execute("""CREATE TABLE executions(
                business TEXT PRIMARY KEY, owner TEXT NOT NULL, domain TEXT NOT NULL,
                origin TEXT NOT NULL, started TEXT NOT NULL, outcome TEXT, proof TEXT)""")
    db.execute("""CREATE TABLE requests(
                id TEXT PRIMARY KEY, business TEXT NOT NULL, seq INTEGER NOT NULL,
                details TEXT, UNIQUE(business,seq))""")
    db.execute("""CREATE TABLE conflicts(
                business TEXT NOT NULL, evidence TEXT NOT NULL, seen TEXT NOT NULL,
                PRIMARY KEY(business,evidence))""")
    db.execute("""CREATE TABLE outbox(
                id TEXT PRIMARY KEY, payload TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)""")


def _matches(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='index_identity'").fetchone():
        return False
    expected = os.getenv("UNIRANK_MODEL_INDEX_ID") or "simulation"
    return [r[0] for r in db.execute("SELECT id FROM index_identity")] == [expected]


@contextmanager
def index(path, *, new_id=None):
    temporary = not os.getenv("UNIRANK_MODEL_INDEX_ID")
    create = new_id or temporary
    if create:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    else:
        require(path.is_file() and path.stat().st_size, "missing model index")
    uri = path.as_uri() + ("?mode=rwc" if create else "?mode=rw")
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if new_id or not tables and temporary:
            if tables:
                require(tables == {"executions", "requests", "conflicts", "outbox"}
                        and not db.execute("SELECT 1 FROM executions WHERE origin='simulation'").fetchone(),
                        "expected original host index")
            else:
                _create(db)
            db.execute("CREATE TABLE index_identity(id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO index_identity VALUES(?)", (new_id or "simulation",))
        else:
            require(_matches(db), "wrong model index")
        yield db


def initialize(root):
    """One-time setup while dispatch is disabled. The host pins this ID independently."""
    path = index_path(root, live=True)
    require(not os.getenv("UNIRANK_MODEL_INDEX_ID"), "index already configured")
    identity = uuid.uuid4().hex
    with index(path, new_id=identity):
        return {"indexId": identity}


@dataclass(frozen=True)
class Claim:
    path: Path
    business: str
    owner: str
    domain: str

    @classmethod
    def for_task(cls, root, business, domain, *, local_key=None, live=False):
        if live:
            require(re.fullmatch("[a-f0-9]{32}", os.getenv("UNIRANK_MODEL_INDEX_ID", "")),
                    "host index id required")
        owner = digest([str(Path(root).resolve()), local_key or business])
        return cls(index_path(root, live=live), business, owner, domain)

    @contextmanager
    def transaction(self, evidence):
        try:
            with index(self.path) as db:
                yield db
        except (ValueError, sqlite3.IntegrityError) as error:
            with index(self.path) as db:
                db.execute("INSERT OR IGNORE INTO conflicts VALUES(?,?,?)",
                           (self.business, digest([self.owner, evidence]), now()))
            raise ValueError("model accounting conflict") from error

    def reserve(self, origin, *, reference=None, ids=()):
        require(origin in {"live", "simulation", "history"}, "invalid origin")
        keys = {self.business, reference} - {None}
        require(all(re.fullmatch("[a-f0-9]{64}", key) for key in keys), "invalid task key")
        with self.transaction([origin, reference]) as db:
            for key in keys:
                prior = db.execute("SELECT * FROM executions WHERE business=?", (key,)).fetchone()
                if prior:
                    require(origin == "history" and prior["origin"] == origin and prior["owner"] == self.owner,
                            "execution already claimed")
                else:
                    db.execute("INSERT INTO executions(business,owner,domain,origin,started) VALUES(?,?,?,?,?)",
                               (key, self.owner, self.domain, origin, now()))
        # A conflicting historical ID must not roll back the dispatch fence.
        for seq, identifier in enumerate(ids, 1):
            if identifier is not None:
                self.observe(seq, identifier)

    def bind_history(self, execution, table):
        snapshot = digest([execution, table])
        with self.transaction(snapshot) as db:
            row = self.owned(db)
            require(row["origin"] == "history" and not row["proof"] and row["outcome"] in (None, snapshot),
                    "changed historical settlement")
            db.execute("UPDATE executions SET outcome=? WHERE business=?", (snapshot, self.business))

    def bind(self, db, seq, identifier):
        require(re.fullmatch("[a-f0-9]{64}", identifier), "request hash")
        db.execute("INSERT OR IGNORE INTO requests(id,business,seq) VALUES(?,?,?)",
                   (identifier, self.business, seq))
        require(db.execute("SELECT 1 FROM requests WHERE id=? AND business=? AND seq=?",
                           (identifier, self.business, seq)).fetchone(), "request already claimed")

    def observe(self, seq, identifier):
        with self.transaction([seq, identifier]) as db:
            self.owned(db)
            self.bind(db, seq, identifier)

    def owned(self, db):
        row = db.execute("SELECT * FROM executions WHERE business=?", (self.business,)).fetchone()
        require(row and row["owner"] == self.owner and row["domain"] == self.domain, "wrong ledger")
        return row

    def proof(self):
        if not self.path.is_file():
            return None
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            if not _matches(db):
                return None
            row = db.execute("SELECT proof FROM executions WHERE business=? AND owner=?",
                             (self.business, self.owner)).fetchone()
            return decode(row[0]) if row and row[0] else None

    def confirmed(self, execution, table):
        if not self.path.is_file() or not self.path.stat().st_size:
            return False
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            if not _matches(db):
                return False
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT origin,proof,outcome FROM executions WHERE business=? AND owner=? AND domain=?",
                             (self.business, self.owner, self.domain)).fetchone()
            if not row or not row["outcome"]:
                return False
            ids = [x[0] for x in db.execute("SELECT id FROM requests WHERE business=? ORDER BY seq",
                                            (self.business,))]
            if ids != [r["id_sha256"] for r in execution["requests"]]:
                return False
            if not row["proof"]:
                return row["origin"] == "history" and row["outcome"] == digest([execution, table])
            return (decode(row["outcome"])["digest"] == digest(execution)
                    and checked_meter(execution, decode(row["proof"])) == table)

    def settle(self, execution, records, ended, *, prior=None):
        from .gateway import MODEL

        with self.transaction([digest(execution), records]) as db:
            row = self.owned(db)
            require(execution["state"] in ("completed", "error"), "unconfirmed result")
            require(row["origin"] == "history" or
                    execution["simulated"] == (row["origin"] == "simulation"), "accounting mode")
            table = checked_meter(execution, records)
            require(prior is None or prior == table, "local invoice changed")
            require(execution.get("model") == MODEL, "model drift")
            ids = [r["id_sha256"] for r in execution["requests"]]
            require(execution.get("requestIds", ids) == ids, "request order")
            require(execution.get("requestsStarted", len(ids)) == len(ids), "incomplete attempts")
            proof = encode(sorted(records))
            outcome = encode(dict(state=execution["state"], digest=digest(execution), ended=ended))
            if row["proof"]:
                require(row["proof"] == proof and row["outcome"] == outcome, "changed invoice")
                return table
            if row["outcome"]:
                require(row["outcome"] == digest([execution, table]), "historical bill changed")
            finished = datetime.fromisoformat(ended)
            require(finished.tzinfo is not None, "missing time zone")
            responses = execution.get("responses", [])
            for seq, req in enumerate(execution["requests"], 1):
                identifier = req["id_sha256"]
                self.bind(db, seq, identifier)
                bill = table[identifier]
                details = dict(bill=bill, tokens=req["tokens"], model=execution["model"],
                               finished=req.get("finishedAt", ended), state=execution["state"],
                               reported=req.get("reported"))
                if req.get("accounting") != "gateway-only" and row["origin"] != "history":
                    require(len(responses) >= seq, "missing model receipt")
                    response = responses[seq - 1]
                    require(response["seq"] == seq and response["id_sha256"] == identifier
                            and response["model"] in ("requested", "mapped"), "model receipt mismatch")
                    start = datetime.fromisoformat(req["startedAt"])
                    end = datetime.fromisoformat(req["finishedAt"])
                    require(start.tzinfo and end.tzinfo and start <= end <= finished, "request time")
                    if execution["state"] == "completed":
                        require(response["finish"] == ("stop" if seq == len(ids) else "tool_calls"),
                                "incomplete model reply")
                    details.update(started=req["startedAt"], response=response)
                db.execute("UPDATE requests SET details=? WHERE id=?", (encode(details), identifier))
                module = USAGE_MODULES.get(self.domain)
                if row["origin"] == "live" and module and (
                        bill["input"] + bill["output"] or module == "alumni" and bill["quota"]):
                    queue_usage(db, module, identifier, details)
            require(db.execute("SELECT count(*) FROM requests WHERE business=?", (self.business,)).fetchone()[0]
                    == len(ids), "unmatched requests")
            db.execute("UPDATE executions SET proof=?,outcome=? WHERE business=?",
                       (proof, outcome, self.business))
            return table


def queue_usage(db, domain, identifier, details):
    import time
    from backend.status.metrics import event, validate

    at = int(datetime.fromisoformat(details["finished"]).timestamp())
    bill = details["bill"]
    cost = {"quota": bill["quota"]} if domain == "alumni" else {}
    item = event(domain, "usage", identifier, at=at, tokens=bill["input"] + bill["output"], **cost)
    validate(item, int(time.time()))
    db.execute("INSERT INTO outbox(id,payload) VALUES(?,?)", (item["id"], encode(item)))


def flush(root, limit=60):
    from .delivery import deliver, enabled

    if not enabled():
        return {"state": "disabled"}
    path = index_path(root, live=True)
    sent = 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        require(os.getenv("UNIRANK_MODEL_INDEX_ID") and _matches(db), "wrong model index")
        for identifier, payload in db.execute(
            "SELECT id,payload FROM outbox WHERE delivered=0 ORDER BY rowid LIMIT ?", (limit,)
        ).fetchall():
            if not deliver(payload):
                return {"state": "deferred", "sent": sent}
            with db:
                sent += db.execute("UPDATE outbox SET delivered=1 WHERE id=? AND delivered=0",
                                   (identifier,)).rowcount
    return {"state": "sent", "sent": sent}
