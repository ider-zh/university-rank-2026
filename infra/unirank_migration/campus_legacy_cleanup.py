"""Quarantine uncached legacy Campus plan history while discovery is idle."""
import argparse
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

from backend.agents.campus.planning import legacy_text, task_for
from backend.harness.receipts import decode, digest, encode, require
from backend.pipelines.campus.inference import validate_plan


@dataclass(frozen=True)
class Files:
    calls: Path
    turns: Path
    index: Path

    def paths(self):
        return {name: str(path) for name, path in vars(self).items()}


def sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write(path, data, *, original=None):
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    name = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if original is not None:
            require(path.read_bytes() == original, "call log changed")
        os.replace(name, path)
        sync_dir(path.parent)
    finally:
        name.unlink(missing_ok=True)


@contextmanager
def locked(files, apply):
    for path in vars(files).values():
        require(path.resolve(strict=True) == path and path.is_file(), f"indirect or invalid file {path}")
    mode = "?mode=rw" if apply else "?mode=ro"
    with closing(sqlite3.connect(files.turns.as_uri() + mode, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("ATTACH DATABASE ? AS claims", (files.index.as_uri() + mode,))
        if apply:
            # SQLite's multi-file atomic commit needs rollback journals on both databases.
            for schema in ("main", "claims"):
                require(db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0] == "delete",
                        "expected DELETE journal mode")
                db.execute(f"PRAGMA {schema}.synchronous=FULL")
                require(not db.execute(f"SELECT 1 FROM {schema}.sqlite_master WHERE type='trigger'").fetchone(),
                        "unexpected database trigger")
        with db:
            db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
            yield db


def cache_snapshot(folder):
    require(folder == folder.resolve() and folder.is_dir(), "invalid plans directory")
    entries = {}
    for path in sorted(folder.glob("*.json")):
        require(not path.is_symlink() and path.is_file(), "indirect plan cache")
        entries[path.name] = digest(path.read_bytes())
    listing = "".join(f"{value}  {name}\n" for name, value in entries.items())
    return dict(count=len(entries), sha256=digest(listing.encode()))


def cached(path, qid, tag):
    if not path.exists():
        return False
    require(not path.is_symlink(), "indirect plan cache")
    try:
        rec = decode(path.read_bytes())
        if (not isinstance(rec, dict) or not legacy_text(rec) or rec.get("error")
                or rec["qid"] != qid or rec["promptHash"] != tag
                or rec["model"] != "newapi/qwen4-35b-a3b"
                or not isinstance(rec["prompt"], str) or digest(rec["prompt"].encode()) != tag):
            return False
        validate_plan(rec)
        return True
    except (ValueError, KeyError, TypeError):
        return False


def tombstone(row, receipt, task, reference):
    return (row["bill"] is None and row.get("spec") is None and row["request_id"] is None and row["previous"] is None
            and row["scope"] == task.scope
            and receipt == dict(key=task.key, reference=reference, reason="legacy.pending",
                                state="execution_unknown", requestIds=[], requests=[], simulated=False))


def reservations(db, business):
    require(not db.execute("SELECT 1 FROM claims.requests WHERE business=?", (business,)).fetchone()
            and not db.execute("SELECT 1 FROM claims.conflicts WHERE business=?", (business,)).fetchone(),
            "request or conflict attached to candidate")
    row = db.execute("SELECT * FROM claims.executions WHERE business=?", (business,)).fetchone()
    return dict(row) if row else None


def scan(original, plans):
    lines = original.splitlines(keepends=True)
    candidates, failures = {}, set()
    cached_count = legacy_count = 0
    for line in lines:
        record = decode(line)
        if not legacy_text(record):
            continue
        legacy_count += 1
        qid, tag, prompt = (record.get(k) for k in ("qid", "promptHash", "prompt"))
        require(isinstance(qid, str) and re.fullmatch(r"Q[1-9][0-9]*", qid)
                and isinstance(prompt, str) and prompt.strip() and digest(prompt.encode()) == tag,
                "invalid legacy plan identity")
        # text_history also fences successful rows when there is no reusable cache.
        if cached(plans / f"{qid}-{tag}.json", qid, tag):
            cached_count += 1
            continue
        ref = digest(line)
        candidates[ref] = task_for(qid, prompt, "plan")
        if record.get("error"):
            failures.add(ref)

    return lines, candidates, failures, cached_count, legacy_count


def plan(db, files, original, owner_root, scan_result):
    lines, candidates, failures, cached_count, legacy_count = scan_result
    require({"bill", "request_id", "previous"} <= {r[1] for r in db.execute("PRAGMA main.table_info(turns)")},
            "incomplete turns schema")
    turns = {row["key"]: dict(row) for row in db.execute("SELECT * FROM turns ORDER BY key")}
    targets, claims = {}, []
    pending = 0
    protected = set()
    for key, row in turns.items():
        receipt = decode(row["receipt"])
        pending += receipt.get("reason") == "legacy.pending"
        ref = receipt.get("reference")
        task = candidates.get(ref)
        if task and key == task.key and tombstone(row, receipt, task, ref):
            targets[key] = ref
        else:
            protected.update((ref, key))

    for key, ref in targets.items():
        require(ref not in protected, "shared legacy reference")
        owner = digest([owner_root, key])
        for business in (key, ref):
            claim = reservations(db, business)
            require(claim and claim["origin"] == "history" and claim["domain"] == "campus"
                    and claim["owner"] == owner and claim["proof"] is None and claim["outcome"] is None,
                    "missing or unsafe history reservation")
            claims.append(claim)

    remove = {}
    for ref, task in candidates.items():
        if ref in protected or task.key in protected:
            continue
        require(not os.path.lexists(files.turns.parent / task.key), "existing task directory")
        if task.key not in targets:
            require(not reservations(db, task.key), "orphan task reservation")
        if ref != targets.get(task.key):
            require(not reservations(db, ref), "orphan reference reservation")
        remove[ref] = task
    hashes = [digest(line) for line in lines]
    cleaned = b"".join(line for line, h in zip(lines, hashes) if h not in remove)
    removed = dict(calls=sum(h in remove for h in hashes), turns=len(targets), claims=len(claims))
    kept = dict(calls=len(lines) - removed["calls"], turns=len(turns) - len(targets),
                legacyCached=cached_count, legacy=legacy_count - removed["calls"],
                claims=db.execute("SELECT count(*) FROM claims.executions").fetchone()[0] - len(claims))
    remaining = pending - len(targets)
    report = dict(removed=removed, kept=kept, remainingPending=remaining,
                  failedQuarantined=sum(h in failures and h in remove for h in hashes),
                  removedTurns=[dict(key=k, reference=ref, qid=remove[ref].subject, promptHash=remove[ref].evidence)
                                for k, ref in targets.items()],
                  affectedQids=sorted({t.subject for t in remove.values()}),
                  warnings=["protected legacy.pending rows remain"] if remaining else [])
    audit = dict(paths=files.paths(), keys=list(targets), claims=claims, lineHashes=[h for h in hashes if h in remove],
                 indexIdentity=digest(db.execute("SELECT id FROM claims.index_identity").fetchone()[0]),
                 tasks=sorted({t.key for t in remove.values()}), before=digest(original), after=digest(cleaned))
    return cleaned, audit, report


def backup(files, folder, original, audit):
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    saved = folder / "turns.sqlite"
    # BEGIN IMMEDIATE already excludes writers. Use a separate reader for sqlite3_backup.
    with closing(sqlite3.connect(files.turns.as_uri() + "?mode=ro", uri=True)) as src, \
            closing(sqlite3.connect(saved)) as dst:
        src.backup(dst)
    saved.chmod(0o600)
    write(folder / "calls.jsonl", original)
    audit["turnsHash"] = digest(saved.read_bytes())
    audit["checksum"] = digest(audit)
    write(folder / "manifest.json", encode(audit).encode())
    sync_dir(folder.parent)


def cleanup(files, folder, owner_root, plans):
    apply = folder is not None
    require(files.calls.resolve(strict=True) == files.calls, "indirect call log")
    original = files.calls.read_bytes()
    snapshot = cache_snapshot(plans)
    scan_result = scan(original, plans)
    with locked(files, apply) as db:
        require(files.calls.read_bytes() == original, "call log changed")
        cleaned, audit, report = plan(db, files, original, owner_root, scan_result)
        report["cache"] = snapshot
        if apply and cleaned != original:
            audit.update(plans=str(plans), report=report)
            backup(files, folder, original, audit)
            require(cache_snapshot(plans) == snapshot, "plan cache changed")
            for claim in audit["claims"]:
                db.execute("DELETE FROM claims.executions WHERE business=?", (claim["business"],))
            for key in audit["keys"]:
                db.execute("DELETE FROM turns WHERE key=?", (key,))
            write(files.calls, cleaned, original=original)
    return dict(report, mode="apply" if apply else "dry-run")


def rollback(folder):
    audit = decode((folder / "manifest.json").read_bytes())
    require(audit.pop("checksum") == digest(audit), "manifest changed")
    files = Files(**{k: Path(v) for k, v in audit["paths"].items()})
    original = (folder / "calls.jsonl").read_bytes()
    saved = folder / "turns.sqlite"
    require(digest(original) == audit["before"] and digest(saved.read_bytes()) == audit["turnsHash"],
            "backup changed")
    require(cache_snapshot(Path(audit["plans"])) == audit["report"]["cache"], "plan cache changed")
    with locked(files, True) as db, closing(sqlite3.connect(saved.as_uri() + "?mode=ro", uri=True)) as src:
        require(digest(db.execute("SELECT id FROM claims.index_identity").fetchone()[0]) == audit["indexIdentity"],
                "model index changed")
        src.row_factory = sqlite3.Row
        current = files.calls.read_bytes()
        require(digest(current) in (audit["before"], audit["after"]), "call log changed since backup")
        # A crash after replace but before SQLite commit leaves both databases at their old state.
        before = [dict(r) for r in src.execute("SELECT * FROM turns ORDER BY key")]
        after = [r for r in before if r["key"] not in audit["keys"]]
        actual = [dict(r) for r in db.execute("SELECT * FROM turns ORDER BY key")]
        require(actual in (before, after), "turns changed since cleanup")
        existing = actual == before
        for key in audit["tasks"]:
            require(not os.path.lexists(files.turns.parent / key), "new task directory")
            if key not in audit["keys"]:
                require(not reservations(db, key), "new task reservation")
        for ref in set(audit["lineHashes"]) - {c["business"] for c in audit["claims"]}:
            require(not reservations(db, ref), "new reference reservation")
        if not existing:
            for key in audit["keys"]:
                row = src.execute("SELECT * FROM turns WHERE key=?", (key,)).fetchone()
                placeholders = ",".join("?" for _ in row)
                db.execute(f"INSERT INTO turns VALUES({placeholders})", tuple(row))
        for claim in audit["claims"]:
            prior = reservations(db, claim["business"])
            require(prior == (claim if existing else None), "reservation changed since cleanup")
            if not existing:
                db.execute("""INSERT INTO claims.executions VALUES(
                    :business,:owner,:domain,:origin,:started,:outcome,:proof)""", claim)
        if current != original:
            write(files.calls, original, original=current)
    return dict(mode="rollback", restoredKeys=audit["keys"], callsHash=audit["before"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    rollback_parser = parser.add_subparsers(dest="command").add_parser("rollback")
    rollback_parser.add_argument("--from-backup", type=Path, required=True)
    parser.add_argument("--calls-jsonl", type=Path)
    parser.add_argument("--plans-dir", type=Path)
    parser.add_argument("--ledger-root", type=Path)
    parser.add_argument("--model-index", type=Path)
    parser.add_argument("--claim-owner-root", help="original absolute ledger path for verifying a relocated copy")
    parser.add_argument("--backup-dir", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "rollback":
        if args.apply or args.dry_run:
            parser.error("rollback only takes --from-backup")
        result = rollback(args.from_backup.absolute())
    else:
        if not args.calls_jsonl or not args.ledger_root or (args.apply and not args.backup_dir):
            parser.error("--calls-jsonl and --ledger-root required, plus --backup-dir for --apply")
        root = args.ledger_root.absolute()
        index = args.model_index or root / "model-index.sqlite"
        files = Files(args.calls_jsonl.absolute(), root / "turns.sqlite", index.absolute())
        plans = args.plans_dir.absolute() if args.plans_dir else files.calls.parent
        result = cleanup(files, args.backup_dir if args.apply else None, args.claim_owner_root or str(root), plans)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
