"""Reserve immutable Research selections. No network or inference entry point."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from .common import direct, environment, mode, require


@contextmanager
def locked(root, apply):
    lock = direct(root / ".runner.lock")
    if not apply and not lock.exists():
        yield
        return
    if apply:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with lock.open("a" if apply else "r") as file:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def preflight(queue, ids):
    with closing(sqlite3.connect(queue.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=1")
        db.execute("BEGIN")
        objects = dict(db.execute("SELECT name,type FROM sqlite_master"))
        require(objects.get("inputs") == "table" and objects.get("university_seeds") == "view",
                "queue needs inputs table and university_seeds view")
        available = {q for q, in db.execute("SELECT qid FROM inputs WHERE qid IN "
                                            "(SELECT qid FROM university_seeds) AND body IS NOT NULL")}
        missing = [q for q in ids if q not in available]
        require(not missing, f"missing {len(missing)} QIDs in inputs or university_seeds: {missing[:10]}")


def completed_from(root, selection, seen):
    # Mirror settled_prefix without exclusive(), which creates stage.lock on old batches.
    from backend.agents.research.ranking import inference

    direct(root / "selection.json")
    done = set()
    for row in selection.pin(root)["schools"]:
        q = row["qid"]
        rec = inference.stored(root, q)
        if not rec:
            require(not (root / "jobs" / q / "attempts").exists()
                    and not (root / "jobs" / q / "audit/dispatched").exists(), f"missing receipt {q}")
            continue
        _, _, spec = inference.selected(root, q)
        ex = rec["execution"]
        require(spec == rec["spec"] and rec["key"] == inference.digest(spec), f"receipt drift {q}")
        require(not ex.get("simulated") and ex["state"] in {"completed", "skipped", "error"},
                f"unresolved or simulated {q}")
        if ex.get("requests"):
            proof = inference.settlement(root, q, rec)
            require(proof and not seen.intersection(proof), f"missing or duplicate settlement {q}")
            seen.update(proof)
        # Terminal errors/skips are also fenced against automatic resubmission.
        done.add(q)
    return done


def schedule(args, execute_batch=None):
    from backend.agents.research.ranking import selection

    require(args.chunk_size > 0 and args.max_chunks > 0, "positive limits required")
    root, queue = direct(args.state_root), direct(args.queue_db)
    require(queue.is_file(), "missing queue")
    require(not root.exists() or root.is_dir(), "invalid state root")
    with locked(root, args.apply), environment(RESEARCH_QUEUE=queue, UNIRANK_SEED_BUNDLE=args.bundle):
        bundle = selection.read_seed_bundle()
        ids = list(selection.seed_records(bundle))
        preflight(queue, ids)
        excluded, invoices = set(), set()
        for old in args.completed_from:
            excluded.update(completed_from(direct(old), selection, invoices))
        chunks = direct(root / "chunks")
        if chunks.exists():
            require(chunks.is_dir(), "invalid chunks")
            for batch in sorted(chunks.glob("chunk-*")):
                direct(batch / "selection.json")
                prior = selection.pin(direct(batch))
                start, size = prior.get("offset", 0), prior.get("size", selection.FIRST)
                require(batch.name == chunk_name(start, size) and prior["release"] == bundle[0].name
                        and prior["file"] == bundle[2]["file"], "use a new state root for a different period")
                pinned = [r["qid"] for r in prior["schools"]]
                require(pinned == ids[start:start+size], "pin drift")
                excluded.update(pinned)
        todo = selection.remaining_pool_chunks(bundle, excluded, args.chunk_size)
        result = []
        for offset, size in todo[:args.max_chunks]:
            batch = direct(chunks / chunk_name(offset, size))
            require(not batch.exists(), "existing batch")
            plan = selection.validate(selection.make_plan(offset=offset, size=size))
            qids = [r["qid"] for r in plan["schools"]]
            require(qids == ids[offset:offset+size] and plan["release"] == bundle[0].name
                    and plan["file"] == bundle[2]["file"], "selection changed")
            if args.apply:
                batch.mkdir(parents=True, mode=0o700)
                require(selection.pin(batch, verify=True, offset=offset, size=size) == plan, "pin changed")
                if execute_batch:
                    execute_batch(batch, plan)
            result.append(dict(offset=offset, size=size, qids=qids))
        return result


def chunk_name(offset, size):
    return f"chunk-{offset:06d}-{size:06d}"


def parse(argv=None):
    p = argparse.ArgumentParser()
    mode(p)
    for name in ("bundle", "queue-db", "state-root"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--pool-ref-src", type=Path)
    p.add_argument("--model-runtime", type=Path)
    p.add_argument("--chunk-size", type=int, default=20)
    p.add_argument("--max-chunks", type=int, default=1)
    p.add_argument("--completed-from", type=Path, action="extend", nargs="+", default=[])
    return p.parse_args(argv)


def main():
    os.umask(0o077)
    args = parse()
    if args.pool_ref_src:
        src = direct(args.pool_ref_src)
        require((src / "backend/agents/research/ranking/selection.py").is_file(), "pool source")
        sys.path.insert(0, str(src))
    if args.model_runtime:
        index = direct(args.model_runtime / "index/model-index.sqlite")
        identity = direct(args.model_runtime / "identity").read_text().strip()
        require(index.is_file() and re.fullmatch("[0-9a-f]{32}", identity), "model runtime")
        os.environ.update(UNIRANK_MODEL_INDEX=str(index), UNIRANK_MODEL_INDEX_ID=identity)
    print(json.dumps(schedule(args)))


if __name__ == "__main__":
    main()
