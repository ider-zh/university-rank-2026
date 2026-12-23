"""Campus discovery, with durable checkpoints and an isolated capture mode."""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from . import config, stage
from .fetch import API, WIKI, Capture, Paused, save, sha
from .fingerprints import Index


def load_ranking():
    path = config.REPO_ROOT / "public" / "data" / config.RELEASE / "ranking.json"
    return json.loads(path.read_bytes())["universities"]


def rotate(qids, counts, attempts):
    """Unvisited first, then oldest attempt. Prefer sparse albums in each round."""
    return sorted(
        qids, key=lambda q: (q in attempts, attempts.get(q, 0) // 86400, counts[q], attempts.get(q, 0))
    )


def summarize(run_id, results, started):
    totals = {
        k: sum(r["detail"][k] for r in results)
        for k in ("candidates", "selected", "rejected", "duplicate", "failed")
    }
    totals.update(
        items=len(results),
        failed_schools=sum(r["status"] == "failed" for r in results),
        no_candidate=sum(r["status"] == "no_candidate" for r in results),
        errors=sum(len(r["detail"]["errors"]) for r in results),
    )
    status = "succeeded"
    if not results or (totals["failed_schools"] == len(results) and not totals["selected"]):
        status = "failed"
    elif totals["failed_schools"] or totals["failed"]:
        status = "partial"
    elif totals["no_candidate"] == len(results):
        status = "no_candidate"
    errors = [f"{r['qid']}: {err}" for r in results for err in r["detail"]["errors"]]
    return {
        "run_id": run_id,
        "status": status,
        "totals": totals,
        "results": results,
        "error": " | ".join(errors[:3]) or None,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


def run(args):
    started = time.monotonic()
    isolated = args.dry_run or args.staging_dir is not None
    journal = None
    root = args.staging_dir or config.REPO_ROOT / "archives" / (
        "campus-dry" if isolated else "discovery"
    )
    root.mkdir(parents=True, exist_ok=True)
    if not isolated:
        from . import journal

        config.load_dotenv()
    reviews = json.loads(args.review_file.read_bytes()) if args.review_file else None
    ranking = {
        row["id"]: row["names"]
        for row in load_ranking()
        if row.get("eligibility", {}).get("status") == "eligible"
    }
    baseline_path = args.baseline or root / "baseline.json"
    baseline = json.loads(baseline_path.read_bytes()) if args.baseline or baseline_path.exists() else []
    if journal:
        baseline.extend(journal.census())
    prior = {}
    for path in (root / "accepted").glob("Q*/*.json"):
        p = json.loads(path.read_bytes())
        webp = root / "webp" / p["qid"] / (p["hash"] + ".webp")
        if sha(webp.read_bytes()) != p["hash"]:
            raise ValueError("checkpoint hash mismatch")
        baseline.append(p)
        if args.resume and p["run"] == args.run_id:
            prior.setdefault(p["qid"], []).append(p)
    index = Index(baseline)
    counts = Counter(
        q
        for q, h in {
            (p.get("qid"), p.get("hash"))
            for p in baseline
            if p.get("set") in (None, "live-f65cfe6", "current") and p.get("hash")
        }
    )
    rotation = root / "rotation.json"
    attempts = json.loads(rotation.read_bytes()) if rotation.exists() else {}
    run_dir = root / "runs" / args.run_id
    state = run_dir / "queue.json"
    if args.resume:
        queue = json.loads(state.read_bytes())
        qids = queue["qids"]
        if (
            (args.qids and args.qids != qids)
            or queue["isolated"] != isolated
            or queue["review"] != bool(reviews)
            or queue.get("commons_only", False) != args.commons_220
            or queue.get("replay") != (str(args.replay_cache.resolve()) if args.replay_cache else None)
        ):
            raise ValueError("resume queue or mode mismatch")
        args.per_qid_limit = queue["limit"]
        args.scene_order = queue.get("scene_order", False)
        args.media_limit = queue.get("media_limit")
    else:
        if state.exists():
            raise ValueError("existing run requires --resume")
        qids = args.qids or (
            list(reviews) if reviews is not None else rotate(list(ranking), counts, attempts)
        )
        qids = qids[: args.limit or None]
        if not qids or set(qids) - ranking.keys():
            raise ValueError("expected eligible ranking QIDs")
        save(
            state,
            {
                "qids": qids,
                "limit": args.per_qid_limit,
                "scene_order": args.scene_order,
                "commons_only": args.commons_220,
                "media_limit": args.media_limit,
                "isolated": isolated,
                "review": bool(reviews),
                "replay": str(args.replay_cache.resolve()) if args.replay_cache else None,
            },
        )
    if journal:
        journal.begin(args, qids)
    capture = Capture(
        root,
        offline=reviews is not None,
        concurrency=args.max_concurrency,
        replay=args.replay_cache,
        commons_only=args.commons_220,
    )
    results = []
    try:
        if args.trigger == "timer" and not capture.offline:
            # A failed egress probe should not consume 31 local inference calls.
            for url in (API,) if capture.commons_only else (API, WIKI):
                try:
                    capture.probe(url)
                    break
                except (Paused, RuntimeError, ValueError):
                    continue
            else:
                raise Paused(
                    "Commons unavailable"
                    if capture.commons_only
                    else "both metadata endpoints unavailable"
                )
        for q in qids:
            checkpoint = run_dir / (q + ".json")
            if args.resume and checkpoint.exists():
                result = json.loads(checkpoint.read_bytes())
                if result["status"] in ("succeeded", "no_candidate"):
                    results.append(result)
                    continue
            result = stage.school(capture, index, q, ranking[q], args, reviews, prior.get(q, ()))
            if journal:
                journal.record(args.run_id, result, ranking[q])
            save(checkpoint, result)
            results.append(result)
            attempts[q] = time.time()
            save(rotation, attempts)
            # Keep the rest of the saved queue pending during an outage.
            if reviews is None and result["status"] == "failed" and capture.stopped:
                break
        report = summarize(args.run_id, results, started)
        if len(results) < len(qids):
            report["pending"] = qids[len(results) :]
            report["status"] = "partial" if report["totals"]["selected"] else "failed"
    except Exception as exc:  # noqa: BLE001 - persist interrupted queue before returning failure
        report = summarize(args.run_id, results, started)
        report.update(
            status="failed",
            error=str(exc) if isinstance(exc, Paused) else type(exc).__name__,
            pending=qids[len(results) :],
        )
    if args.replay_cache:
        checkpoint_count = sum(len(prior.get(r["qid"], [])) for r in results)
        report.update(
            mode="raw-cache-replay",
            http_requests=0,
            model_calls=0,
            new_photos=0,
            staged_this_invocation=report["totals"]["selected"] - checkpoint_count,
            uncached_attempts=sum(r["detail"]["uncached"] for r in results),
        )
    save(run_dir / "report.json", report)
    if journal:
        journal.finish(report)
    return report


def build_parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--qids", default="")
    p.add_argument(
        "--commons-220",
        action="store_true",
        help="227 staging only. Restrict HTTP to Commons through the approved proxy",
    )
    p.add_argument(
        "--scope",
        choices=["core", "catalog", "all"],
        default="core",
        help="Eligible ranking schools. core defaults to a rotating batch of 31.",
    )
    p.add_argument("--limit", type=int)
    p.add_argument("--per-qid-limit", type=int, default=6)
    p.add_argument(
        "--scene-order", action="store_true", help="Rank bounded metadata before downloading images"
    )
    p.add_argument(
        "--media-limit", type=int, help="Maximum distinct media URLs attempted per school and run"
    )
    p.add_argument("--max-concurrency", type=int, choices=(1, 2), default=1)
    p.add_argument("--dry-run", action="store_true", help="No DB. Collect in archives/campus-dry.")
    p.add_argument("--staging-dir", type=Path, help="Isolated collection directory. No DB.")
    p.add_argument("--baseline", type=Path, help="JSON array of existing photo fingerprints")
    p.add_argument(
        "--replay-cache", type=Path, help="Read-only HTTP and inference inputs. Never fetch misses."
    )
    p.add_argument(
        "--review-file", type=Path, help="Replay reviewed captures from staging, network disabled"
    )
    p.add_argument(
        "--remote-227", action="store_true", help="Use 227 inference over SSH from capture host"
    )
    p.add_argument("--run-id")
    p.add_argument("--resume", action="store_true")
    p.add_argument("--trigger", choices=["manual", "timer", "retry"], default="manual")
    p.add_argument("--report", type=Path)
    return p


def main(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    args.qids = list(dict.fromkeys(q.strip() for q in args.qids.split(",") if q.strip()))
    if args.commons_220 and (not args.staging_dir or args.remote_227 or args.review_file):
        parser.error("--commons-220 requires local inference and isolated staging")
    if args.replay_cache and (
        not args.staging_dir
        or args.review_file
        or args.remote_227
        or args.staging_dir.resolve().is_relative_to(args.replay_cache.resolve())
        or (args.report and args.report.resolve().is_relative_to(args.replay_cache.resolve()))
    ):
        parser.error("--replay-cache requires separate staging and cannot use review input or SSH")
    if args.review_file and args.trigger == "timer":
        parser.error("review input is only supported for manual offline runs")
    if args.resume and not args.run_id:
        parser.error("--resume requires --run-id")
    args.run_id = args.run_id or datetime.now(UTC).strftime("discovery-%Y%m%dT%H%M%S%fZ")
    if not re.fullmatch("[A-Za-z0-9_-]{1,96}", args.run_id):
        parser.error("invalid run ID")
    if args.review_file and not (args.staging_dir and args.baseline):
        parser.error("review replay requires --staging-dir and --baseline")
    if args.limit is None and not args.qids and not args.review_file and args.scope == "core":
        args.limit = 31
    if args.review_file and (args.scene_order or args.media_limit is not None):
        parser.error("Discovery options require automatic inputs")
    if (
        (args.limit is not None and args.limit < 1)
        or args.per_qid_limit < 1
        or (args.media_limit is not None and args.media_limit < 1)
    ):
        parser.error("limits must be positive")
    try:
        report = run(args)
    except Exception as exc:  # noqa: BLE001 - avoid printing secrets from transport exceptions
        report = {"run_id": args.run_id, "status": "failed", "error": type(exc).__name__}
    if args.report:
        save(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] in ("succeeded", "no_candidate") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
