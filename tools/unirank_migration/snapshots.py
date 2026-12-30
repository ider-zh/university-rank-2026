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


def fingerprints(roots):
    result = {IDENTITY: digest(resolve_file(roots, IDENTITY))}
    for name in files(roots):
        path = resolve_file(roots, name)
        result[name] = digest(path)
        for suffix in ("-wal", "-journal"):
            sidecar = Path(str(path) + suffix)
            if sidecar.exists() and sidecar.stat().st_size:
                result[name + suffix] = digest(sidecar)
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


def restore(stage, roots, sums):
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
