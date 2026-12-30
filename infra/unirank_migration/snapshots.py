"""Self-contained helpers also passed to python3 over SSH by the runbook."""
from contextlib import closing, ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3

SHARE = Path("/home/ider/.local/share")
AGENT = SHARE / "unirank/agent-250"
GLOBAL = SHARE / "unirank/wiki-extract/rank-full-20261207-r1"
REFRESH = SHARE / "unirank/wiki-extract/thousand-a0e30d"
ROOTS = {"wiki-global": GLOBAL, "wiki-refresh": REFRESH, "runtime": AGENT / "runtime"}
FILES = ["wiki-global/queue.db", "wiki-refresh/live/state/queue/queue.db",
         "runtime/index/model-index.sqlite",
         *(f"runtime/harness/{d}/turns.sqlite" for d in ("wiki-global", "wiki-refresh", "news", "campus"))]
IDENTITY = "runtime/identity"
MODEL_INDEX = "runtime/index/model-index.sqlite"
WIKI_PREFIXES = ("wiki-global/", "wiki-refresh/", "runtime/harness/wiki-global/",
                 "runtime/harness/wiki-refresh/")


def migrated_key(name):
    # news/campus/alumni may still write model-index and their ledgers on 227 during the 229 run.
    base = name
    for suffix in ("-wal", "-journal"):
        if base.endswith(suffix):
            base = base[:-len(suffix)]
            break
    return base == IDENTITY or base.startswith(WIKI_PREFIXES)


def checked(path):
    if path.resolve() != path.absolute():
        raise ValueError(f"indirect path {path}")
    return path


def digest(path):
    with checked(path).open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def resolve_file(roots, key):
    group, rest = key.split("/", 1)
    if ".." in Path(rest).parts or Path(rest).is_absolute():
        raise ValueError("invalid snapshot key")
    return checked(roots[group] / rest)


def readonly(path):
    db = sqlite3.connect(checked(path).as_uri() + "?mode=ro", uri=True)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return closing(db)


def copy_db(source, target):
    checked(target).parent.mkdir(parents=True, exist_ok=True)
    with readonly(source) as db, closing(sqlite3.connect(target)) as out:
        db.backup(out)
        if out.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError(f"damaged database {target}")


def counts(queue):
    with readonly(queue) as db:
        states = dict(db.execute("SELECT state,count(*) FROM jobs GROUP BY state"))
        return dict(jobs=sum(states.values()), value=states.get("value", 0), empty=states.get("empty", 0),
                    inputs=db.execute("SELECT count(*) FROM inputs").fetchone()[0])


def files(roots):
    names = set(FILES)
    for group, root in roots.items():
        for suffix in ("*.db", "*.sqlite", "*.sqlite3"):
            for p in root.rglob(suffix):
                names.add(group + "/" + str(p.relative_to(root)))
    return sorted(names)


def db_digest(path):
    # Hash a fresh SQLite .backup image so WAL checkpoints or sidecar cleanup do not look like writer drift.
    import tempfile
    with tempfile.TemporaryDirectory(dir=str(Path.home())) as tmp:
        target = Path(tmp) / "snapshot.db"
        copy_db(checked(path), target)
        return digest(target)


def fingerprints(roots):
    # Only state owned exclusively by migrated wiki workers gates cutover/rollback drift checks.
    result = {IDENTITY: digest(resolve_file(roots, IDENTITY))}
    for name in files(roots):
        if not migrated_key(name):
            continue
        path = resolve_file(roots, name)
        result[name] = db_digest(path)
    return result


def backup(roots, stage):
    os.umask(0o077)
    checked(stage).mkdir(parents=True, mode=0o700)
    before = fingerprints(roots)
    sums = {}
    for key in files(roots) + [IDENTITY]:
        src, target = resolve_file(roots, key), stage / key
        if key == IDENTITY:
            shutil.copy2(src, target)
        else:
            copy_db(src, target)
        sums[key] = digest(target)
    if before != fingerprints(roots):
        raise ValueError("writers still active")
    return dict(hashes=sums, original=before, counts=counts(stage / FILES[0]))


def merge_model_index(src_path, dst_path):
    # Row-wise union of 229's index into a working copy of 227's current index.
    # Wiki executions from 229 win for their own business rows; 227-only news/campus rows stay intact.
    src = sqlite3.connect(checked(src_path).as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(str(checked(dst_path)), timeout=30, isolation_level=None)
    stats = {}
    try:
        dst.execute("BEGIN IMMEDIATE")
        try:
            ids_src = src.execute("SELECT id FROM index_identity").fetchall()
            ids_dst = dst.execute("SELECT id FROM index_identity").fetchall()
            if len(ids_src) != 1 or ids_src != ids_dst:
                raise ValueError("model index identity mismatch")
            exec_cols = [r[1] for r in src.execute("PRAGMA table_info(executions)")]
            domain_col = exec_cols.index("domain")
            pk_col = exec_cols[0]
            src_exec = {r[0]: r for r in src.execute("SELECT * FROM executions")}
            dst_exec = {r[0]: r for r in dst.execute("SELECT * FROM executions")}
            cols = len(exec_cols)
            placeholders = ",".join("?" for _ in range(cols))
            set_sql = ",".join(f"{c}=?" for c in exec_cols[1:])
            added = updated = 0
            for business, row in src_exec.items():
                old = dst_exec.get(business)
                if old is None:
                    dst.execute(f"INSERT INTO executions VALUES({placeholders})", row)
                    added += 1
                elif tuple(old) != tuple(row) and row[domain_col] in ("wiki-global", "wiki-refresh"):
                    dst.execute(f"UPDATE executions SET {set_sql} WHERE {pk_col}=?",
                                tuple(row[i] for i in range(cols) if i != 0) + (business,))
                    updated += 1
            req_cols = len(src.execute("PRAGMA table_info(requests)").fetchall())
            req_ph = ",".join("?" for _ in range(req_cols))
            before_req = dst.execute("SELECT count(*) FROM requests").fetchone()[0]
            dst.executemany(f"INSERT OR IGNORE INTO requests VALUES({req_ph})",
                            src.execute("SELECT * FROM requests").fetchall())
            after_req = dst.execute("SELECT count(*) FROM requests").fetchone()[0]
            con_cols = len(src.execute("PRAGMA table_info(conflicts)").fetchall())
            dst.executemany(f"INSERT OR IGNORE INTO conflicts VALUES({','.join('?' for _ in range(con_cols))})",
                            src.execute("SELECT * FROM conflicts").fetchall())
            dst.executemany("INSERT OR IGNORE INTO outbox(id,payload,delivered) VALUES(?,?,0)",
                            [(r[0], r[1]) for r in src.execute("SELECT * FROM outbox").fetchall()])
            dst.executemany("UPDATE outbox SET delivered=1 WHERE id=? AND delivered=0",
                            [(r[0],) for r in src.execute("SELECT id FROM outbox WHERE delivered=1").fetchall()])
            dst.executemany("INSERT OR REPLACE INTO outbox_retry(id,turn) VALUES(?,?)",
                            src.execute("SELECT * FROM outbox_retry").fetchall())
            stats = dict(executionsAdded=added, executionsUpdated=updated,
                         requestsAdded=after_req - before_req,
                         executionsTotal=dst.execute("SELECT count(*) FROM executions").fetchone()[0],
                         outboxPending=dst.execute("SELECT count(*) FROM outbox WHERE delivered=0").fetchone()[0])
            dst.execute("COMMIT")
        except BaseException:
            dst.execute("ROLLBACK")
            raise
    finally:
        src.close()
        dst.close()
    with readonly(Path(dst_path)) as check:
        if check.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("merged model index failed quick_check")
    return stats


def restore(stage, roots, sums, backfill=False):
    if backfill:
        # Backfill: restore only wiki-owned DBs/identity; merge shared model-index into live 227 DB.
        required = sorted({k for k in sums if migrated_key(k) and k != MODEL_INDEX} - {IDENTITY})
        if MODEL_INDEX not in sums or IDENTITY not in sums:
            raise ValueError("incomplete backfill snapshot")
        for name in sums:
            resolve_file(roots, name)
            if digest(stage / name) != sums[name]:
                raise ValueError(f"sha256 mismatch {name}")
            if name != IDENTITY:
                with readonly(stage / name) as db:
                    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                        raise ValueError(f"quick_check {name}")
        identity = resolve_file(roots, IDENTITY)
        if identity.exists() and digest(identity) != sums[IDENTITY]:
            raise ValueError("identity conflict")
        for name in required:
            copy_db(stage / name, resolve_file(roots, name))
        if not identity.exists():
            shutil.copy2(stage / IDENTITY, identity)
        return merge_model_index(stage / MODEL_INDEX, resolve_file(roots, MODEL_INDEX))
    if not set(FILES + [IDENTITY]) <= sums.keys():
        raise ValueError("incomplete snapshot")
    for name, expected in sums.items():
        resolve_file(roots, name)
        if digest(stage / name) != expected:
            raise ValueError(f"sha256 mismatch {name}")
        if name != IDENTITY:
            with readonly(stage / name) as db:
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise ValueError(f"quick_check {name}")
    identity = resolve_file(roots, IDENTITY)
    if identity.exists() and digest(identity) != sums[IDENTITY]:
        raise ValueError("identity conflict")
    for name in sums:
        dst = resolve_file(roots, name)
        if name == IDENTITY:
            if not dst.exists():
                shutil.copy2(stage / name, dst)
        else:
            copy_db(stage / name, dst)


def archive_inbox(window):
    inbox = checked(SHARE / "unirank-status/wiki-229.json")
    if inbox.exists():
        checked(window).mkdir(parents=True, exist_ok=True)
        inbox.rename(window / "last-wiki-229.json")


def unlocked(roots, campus):
    paths = [roots["wiki-global"] / "worker.lock"]
    paths.extend(roots["wiki-refresh"] / "live/state" / (name + ".lock")
                 for name in ("consumer", "scan", "cache"))
    if campus:
        paths.append(SHARE / "unirank-campus/discovery-20261221-blind/stage/cycle.lock")
    with ExitStack() as stack:
        for path in paths:
            if checked(path).exists():
                fcntl.flock(stack.enter_context(path.open("rb")), fcntl.LOCK_EX | fcntl.LOCK_NB)
    return True
