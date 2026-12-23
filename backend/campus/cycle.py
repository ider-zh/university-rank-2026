"""One locked, file-only batch over a verified public ranking snapshot."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from . import config, worker
from .fetch import save, sha


def read(path):
    return json.loads(path.read_bytes())


def catalog(coverage):
    path = config.REPO_ROOT / "public" / "data" / config.RELEASE / "ranking.json"
    if sha(path.read_bytes()) != coverage["ranking_sha256"]:
        raise ValueError("ranking changed since coverage audit")
    rows = worker.load_ranking()
    eligible = [r["id"] for r in rows if r.get("eligibility", {}).get("status") == "eligible"]
    counts = coverage["albums"]
    if (
        len(eligible) != 1000
        or len(set(eligible)) != 1000
        or set(counts) != set(eligible)
        or not all(
            re.fullmatch(r"Q[1-9]\d*", q) and type(n) is int and n >= 0 for q, n in counts.items()
        )
    ):
        raise ValueError("expected exactly 1000 audited eligible schools")
    return eligible


def rotation(eligible, counts, staged):
    # Empty albums first. Within each tier favor schools with fewer local candidates.
    return sorted(eligible, key=lambda q: (counts[q], staged[q]))


def select_batch(root, coverage, limit):
    eligible = catalog(coverage)
    current = root / "cycle.json"
    state = read(current) if current.exists() else {}
    if state and (
        state["ranking"] != coverage["ranking_sha256"]
        or set(state["order"]) != set(eligible)
        or len(state["order"]) != len(eligible)
    ):
        raise ValueError("cycle snapshot mismatch")
    if not state or state["offset"] == len(eligible):
        staged = Counter(coverage.get("seeded", {}))
        staged.update(p.parent.name for p in (root / "accepted").glob("Q*/*.json"))
        state = {
            "ranking": coverage["ranking_sha256"],
            "round": state.get("round", 0) + 1,
            "order": rotation(eligible, coverage["albums"], staged),
            "offset": 0,
            "batches": [],
        }
    if not state.get("active"):
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        state["active"] = {
            "run": f"cycle-{state['round']}-{stamp}",
            "qids": state["order"][state["offset"] : state["offset"] + limit],
        }
        save(current, state)
    return state


def advance(root, state, report):
    active = state["active"]
    seen = [r["qid"] for r in report["results"]]
    if report["run_id"] != active["run"] or seen != active["qids"][: len(seen)]:
        raise ValueError("batch report mismatch")
    if report.get("pending") or len(seen) != len(active["qids"]):
        return
    # A terminal source failure is recorded and retried next round. Outages
    # leave pending work on the same run instead of advancing the cursor.
    state["batches"].append(
        {
            **active,
            "status": report["status"],
            "selected": report["totals"]["selected"],
            "failed": [r["qid"] for r in report["results"] if r["status"] == "failed"],
        }
    )
    state["offset"] += len(seen)
    del state["active"]
    save(root / "cycle.json", state)
    if state["offset"] == len(state["order"]):
        save(root / "completed" / f"round-{state['round']}.json", state)


def run(root, limit):
    coverage = read(root / "coverage.json")
    base = root / "baseline.json"
    if sha(base.read_bytes()) != coverage["baseline_sha256"]:
        raise ValueError("baseline changed since coverage audit")
    state = select_batch(root, coverage, limit)
    active = state["active"]
    run_id = active["run"]
    resume = (root / "runs" / run_id / "queue.json").is_file()
    argv = [
        "--staging-dir",
        str(root),
        "--baseline",
        str(base),
        "--commons-220",
        "--scope",
        "catalog",
        "--qids",
        ",".join(active["qids"]),
        "--trigger",
        "timer",
        "--scene-order",
        "--max-concurrency",
        "1",
        "--per-qid-limit",
        "3",
        "--media-limit",
        "5",
        "--run-id",
        run_id,
    ]
    if resume:
        argv.append("--resume")
    args = worker.build_parser().parse_args(argv)
    args.qids = active["qids"]
    report = worker.run(args)
    advance(root, state, report)
    summary = {k: report[k] for k in ("run_id", "status", "totals", "duration_ms")}
    summary["round"] = state["round"]
    summary["offset"] = state["offset"]
    summary["pending"] = report.get("pending", [])
    save(root / "latest.json", summary)
    print(json.dumps(summary), flush=True)
    return cycle_exit(summary) if "active" not in state else 1


def cycle_exit(summary):
    if summary["status"] in ("succeeded", "no_candidate"):
        return 0
    if (summary["status"] == "partial" and not summary.get("pending")
            and summary["totals"].get("selected", 0) > 0):
        return 0
    return 1


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-dir", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=31, choices=range(1, 32))
    args = parser.parse_args()
    with (args.staging_dir / "cycle.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return run(args.staging_dir, args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
