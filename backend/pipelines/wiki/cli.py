"""Command-line entry point: python -m backend.pipelines.wiki.cli <command> ..."""

from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

from .adapters import (
    CachedWikipediaAdapter,
    Fixture220Adapter,
    FixtureExtractionAdapter,
    Http220Adapter,
    ModelExtractionAdapter,
    RateLimiter,
    Replay220Adapter,
)
from .batch import rollback_candidates, seal_batch, validate_batch
from .consumer import Consumer, rollback_queue, scan_queue
from .fields import EXTRACTION_VERSION
from .pipeline import canonical_bytes, run_pipeline, sha256_bytes
from .durable_queue import DurableQueue
from .status_events import Emitter
from .tags import evaluate as evaluate_tags
from .tags import query as query_tags
from .validate import finalize_idempotency, finalize_replay_consistency, validate_input, validate_output


def _load_input(path: str) -> dict:
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    issues = validate_input(obj)
    if issues:
        raise ValueError("; ".join(issues))
    return obj


def _adapter(args, obj, limiter) -> object:
    if args.adapter == "fixture":
        if args.extractor != "fixture":
            raise ValueError("fixture source requires fixture extraction")
        if not args.fixture:
            raise ValueError("--fixture is required with --adapter fixture")
        return Fixture220Adapter(args.fixture)
    if args.extractor != "harness" or any(not item.get("expected_name") or not item.get("reason")
                                              or not item.get("forced_primary_language") for item in obj["items"]):
        raise ValueError("live runs require harness, expected_name and a justified primary language")
    if any(set(i.get("revisions", {})) != {"en", i["forced_primary_language"]} for i in obj["items"]):
        raise ValueError("pin each selected live revision")
    return Http220Adapter(base_url=args.base_url, limiter=limiter,
                          pins={i["qid"]: i.get("revisions", {}) for i in obj["items"]})


def _extractor(args) -> object:
    if args.extractor == "fixture":
        return FixtureExtractionAdapter()
    replay = hasattr(args, "source_cache")
    return ModelExtractionAdapter(cache=Path(args.source_cache) if replay else Path(args.out) / "cache",
                                     replay=replay)


def cmd_run(args) -> int:
    limiter = RateLimiter(
        0.0 if args.adapter == "fixture" else max(0.25, float(os.environ.get("UNIRANK_220_MIN_INTERVAL", "1.0"))),
        1 if os.environ.get("UNIRANK_220_ALLOW_ONE_RETRY") == "1" else 0,
    )
    obj = _load_input(args.input)
    adapter = CachedWikipediaAdapter(_adapter(args, obj, limiter), Path(args.out) / "cache", limiter)
    result = run_pipeline(
        obj,
        adapter,
        _extractor(args),
        args.out,
        replay=False,
        resume=not args.no_resume,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["validation_ok"] and (args.adapter == "fixture" or not result["errors"]) else 1


def cmd_replay(args) -> int:
    source_run = Path(args.source_cache).resolve().parent
    out = Path(args.out).resolve()
    if out == source_run or out.is_relative_to(Path(args.source_cache).resolve()):
        raise ValueError("replay requires a separate output")
    obj = _load_input(args.input)
    manifest = json.loads((source_run / "manifest.json").read_text(encoding="utf-8"))
    if manifest["adapter_versions"]["extraction"] == ModelExtractionAdapter.version:
        args.extractor = "harness"
        if manifest["input_sha256"] != sha256_bytes(canonical_bytes(obj)):
            raise ValueError("live replay input differs from the recorded input")
        if not validate_output(source_run)["ok"]:
            raise ValueError("invalid live run")
        shutil.copytree(args.source_cache, out / "cache", dirs_exist_ok=True)
    result = run_pipeline(
        obj,
        Replay220Adapter(args.source_cache),
        _extractor(args),
        args.out,
        replay=True,
        resume=False,
    )
    consistent = (source_run / "records.jsonl").read_bytes() == (out / "records.jsonl").read_bytes()
    if args.extractor == "harness":
        consistent = consistent and snapshot(source_run) == snapshot(out)
    finalize_replay_consistency(args.out, consistent)
    finalize_replay_consistency(source_run, consistent)
    result["replay_consistent"] = consistent
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["validation_ok"] and consistent else 1


def cmd_validate(args) -> int:
    result = validate_output(args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


def snapshot(directory: str) -> dict:
    root = Path(directory)
    files = {
        "records.jsonl": (root / "records.jsonl").read_bytes(),
        "errors.jsonl": (root / "errors.jsonl").read_bytes(),
    }
    for path in sorted((root / "selection").glob("*.json")):
        files[f"selection/{path.name}"] = path.read_bytes()
    return files


def cmd_idempotency(args) -> int:
    left, right = snapshot(args.a), snapshot(args.b)
    same = left == right
    for directory in (args.a, args.b):
        finalize_idempotency(directory, same)
    print(json.dumps({"identical": same, "compared": sorted(left), "rows": len(left["records.jsonl"].splitlines())}, ensure_ascii=False))
    return 0 if same else 1


def cmd_tags(args) -> int:
    if not args.enabled:
        print(json.dumps({"enabled": False, "skipped": True}))
        return 0
    if args.live_run:
        from .live_tags import evaluate_live
        report = evaluate_live(args)
    else:
        report = evaluate_tags(args.dictionary, args.examples, args.out)
    print(json.dumps({
        "total": report["total"],
        "real": report["real"],
        "fixture": report["fixture"],
        "cases": [
            {
                "case_id": c["case_id"], "label": c["label"], "expected": c["expected"],
                "decision": c["decision"], "evidence_state": c["evidence_state"],
                "fixture": c["fixture"], "evidence_origin": c["evidence_origin"],
            }
            for c in report["cases"]
        ],
        "coverage_gaps": report["coverage_gaps"],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_tag_query(args) -> int:
    rows = query_tags(args.out, qid=args.qid, label=args.label)
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


# ---------------------------------------------------------------------------
# 227 durable queue / consumer / batch sealing (item 101 follow-up)
# ---------------------------------------------------------------------------

import re as _re

_QID_RE = _re.compile(r"^Q[1-9][0-9]*$")


def _load_roster(path: str) -> list[dict]:
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    items = obj["items"] if isinstance(obj, dict) and "items" in obj else obj
    if not isinstance(items, list) or not items:
        raise ValueError("roster must be a non-empty list of schools")
    for item in items:
        if not _QID_RE.fullmatch(item.get("qid", "")):
            raise ValueError(f"invalid qid in roster: {item.get('qid')!r}")
    return items


def cmd_scan(args) -> int:
    items = _load_roster(args.input)
    if not (args.batch or args.state):
        raise ValueError("queue-scan requires --batch or --state")
    state_dir = Path(args.state) if args.state else Path(args.batch) / "state"
    queue = DurableQueue(state_dir / "queue", max_attempts=args.max_attempts,
                         lease_seconds=args.lease_seconds)
    try:
        result = scan_queue(queue, items, args.extraction_version)
    finally:
        queue.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_consume(args) -> int:
    batch = Path(args.batch)
    queue = DurableQueue(batch / "state" / "queue", max_attempts=args.max_attempts,
                         lease_seconds=args.lease_seconds)
    emitter = Emitter(args.transport, db_path=batch / "status" / "events.db",
                      event_log_path=batch / "status-events.jsonl")
    consumer = Consumer(
        batch, queue=queue, emitter=emitter, adapter_name=args.adapter,
        fixture_path=args.fixture, facts_extractor=args.facts_extractor,
        profile_extractor=args.profile_extractor, owner=args.owner,
        lease_seconds=args.lease_seconds, batch_size=args.limit,
        max_inflight=args.max_inflight,
    )
    try:
        if args.once:
            summary = consumer.run_pass(args.limit)
        else:
            summary = consumer.serve(idle_seconds=args.idle_seconds, max_passes=args.max_passes)
    finally:
        queue.close()
    health = consumer.health()
    print(json.dumps({"summary": summary, "health": health}, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_health(args) -> int:
    batch = Path(args.batch)
    queue = DurableQueue(batch / "state" / "queue")
    try:
        health_path = batch / "health.json"
        health = json.loads(health_path.read_text(encoding="utf-8")) if health_path.is_file() \
            else {"queue": queue.health()}
    finally:
        queue.close()
    print(json.dumps(health, ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_rollback(args) -> int:
    batch = Path(args.batch)
    out: dict = {}
    if args.scope in ("queue", "all"):
        queue = DurableQueue(batch / "state" / "queue")
        try:
            out["queue"] = rollback_queue(queue, args.extraction_version)
        finally:
            queue.close()
    if args.scope in ("candidates", "all"):
        out["candidates"] = rollback_candidates(batch, args.baseline)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_seal(args) -> int:
    proof = seal_batch(args.batch, args.baseline)
    print(json.dumps(proof, ensure_ascii=False, indent=2, default=str))
    return 0 if proof["validation"]["ok"] else 1


def cmd_validate_batch(args) -> int:
    report = validate_batch(args.batch)
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if report["ok"] else 1


def cmd_live_cases(args) -> int:
    from .tag_normalize import write_live_cases
    cases = write_live_cases(args.proof, args.tag_records, args.out)
    print(json.dumps({
        "count": len(cases),
        "cases": [
            {"case_id": c["case_id"], "qid": c["qid"], "label": c["label"],
             "decision": c["decision"], "evidence_state": c["evidence_state"]}
            for c in cases
        ],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_normalize_compare(args) -> int:
    from .tag_normalize import compare_records
    report = compare_records(args.a, args.b)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run extraction against a 220 adapter")
    run.add_argument("--input", required=True)
    run.add_argument("--adapter", choices=["fixture", "http"], default="fixture")
    run.add_argument("--fixture", help="fixture responses JSON (fixture adapter)")
    run.add_argument("--base-url", help="220 base URL (http adapter; or UNIRANK_220_BASE_URL)")
    run.add_argument("--extractor", choices=["fixture", "harness"], default="fixture")
    run.add_argument("--out", required=True)
    run.add_argument("--no-resume", action="store_true")
    run.set_defaults(func=cmd_run)

    replay = sub.add_parser("replay", help="offline replay from a run cache")
    replay.add_argument("--input", required=True)
    replay.add_argument("--source-cache", required=True)
    replay.add_argument("--extractor", choices=["fixture", "harness"], default="fixture")
    replay.add_argument("--out", required=True)
    replay.set_defaults(func=cmd_replay)

    validate = sub.add_parser("validate", help="validate a run output against the contract")
    validate.add_argument("--out", required=True)
    validate.set_defaults(func=cmd_validate)

    idem = sub.add_parser("idempotency", help="compare two runs and mark reports")
    idem.add_argument("--a", required=True)
    idem.add_argument("--b", required=True)
    idem.set_defaults(func=cmd_idempotency)

    tags = sub.add_parser("tags", help="evaluate the tag validation set (independent switch)")
    tags.add_argument("--dictionary", default=str(Path(__file__).parent / "fixtures/tags/label-dictionary.json"))
    tags.add_argument("--examples", default=str(Path(__file__).parent / "fixtures/tags/validation-examples.jsonl"))
    tags.add_argument("--out", required=True)
    tags.add_argument("--enabled", action="store_true", help="enable the tag increment")
    tags.add_argument("--live-run", help="validated HTTP run to evaluate independently")
    tags.add_argument("--snapshot", default="live/snapshot.json")
    tags.add_argument("--offline", action="store_true", help="require cached label selections")
    tags.set_defaults(func=cmd_tags)

    tag_query = sub.add_parser("tag-query", help="query tag results by school and/or label")
    tag_query.add_argument("--out", required=True)
    tag_query.add_argument("--qid")
    tag_query.add_argument("--label")
    tag_query.set_defaults(func=cmd_tag_query)

    # -- 227 durable queue / consumer -----------------------------------

    scan = sub.add_parser("queue-scan", help="idempotent incremental scan: enqueue new/changed schools")
    scan.add_argument("--input", required=True, help="roster JSON (list or {items: [...]})")
    scan.add_argument("--batch", help="batch directory; queue lives under <batch>/state/queue")
    scan.add_argument("--state", help="override queue state directory (defaults to <batch>/state)")
    scan.add_argument("--extraction-version", default=EXTRACTION_VERSION)
    scan.add_argument("--max-attempts", type=int, default=3)
    scan.add_argument("--lease-seconds", type=float, default=300.0)
    scan.set_defaults(func=cmd_scan)

    consume = sub.add_parser("consume", help="resumable resident consumer loop")
    consume.add_argument("--batch", required=True, help="batch output directory")
    consume.add_argument("--adapter", choices=["fixture", "http"], default="fixture")
    consume.add_argument("--fixture", help="fixture responses JSON (fixture adapter)")
    consume.add_argument("--facts-extractor", choices=["fixture", "harness"], default="fixture")
    consume.add_argument("--profile-extractor", choices=["fixture", "harness"], default="fixture")
    consume.add_argument("--transport", choices=["disabled", "local", "ssh"], default="disabled")
    consume.add_argument("--limit", type=int, default=8)
    consume.add_argument("--max-inflight", type=int, default=1)
    consume.add_argument("--lease-seconds", type=float, default=300.0)
    consume.add_argument("--max-attempts", type=int, default=3)
    consume.add_argument("--owner", default="consumer-227")
    consume.add_argument("--once", action="store_true", help="process one pass then exit")
    consume.add_argument("--idle-seconds", type=float, default=10.0)
    consume.add_argument("--max-passes", type=int, default=None)
    consume.set_defaults(func=cmd_consume)

    health = sub.add_parser("health", help="print queue / consumer health")
    health.add_argument("--batch", required=True)
    health.set_defaults(func=cmd_health)

    rollback = sub.add_parser("rollback", help="roll back queue and/or candidate partition")
    rollback.add_argument("--batch", required=True)
    rollback.add_argument("--scope", choices=["queue", "candidates", "all"], default="all")
    rollback.add_argument("--baseline", help="prior sealed batch directory (candidate rollback)")
    rollback.add_argument("--extraction-version", default=None)
    rollback.set_defaults(func=cmd_rollback)

    seal = sub.add_parser("seal", help="validate and seal a traceable candidate batch")
    seal.add_argument("--batch", required=True)
    seal.add_argument("--baseline", help="prior sealed batch for baseline diff")
    seal.set_defaults(func=cmd_seal)

    validate_batch = sub.add_parser("validate-batch", help="validate base + profile + isolation")
    validate_batch.add_argument("--batch", required=True)
    validate_batch.set_defaults(func=cmd_validate_batch)
    live_cases = sub.add_parser("live-cases", help="build the five live tag cases from the upstream 227 proof (read-only)")
    live_cases.add_argument("--proof", default=str(Path(__file__).parent / "fixtures/live-227/proof.json"))
    live_cases.add_argument("--tag-records", default=str(Path(__file__).parent / "fixtures/live-227/tag-records.jsonl"))
    live_cases.add_argument("--out", required=True)
    live_cases.set_defaults(func=cmd_live_cases)

    normalize_compare = sub.add_parser("normalize-compare", help="normalize and diff two tag record files record-by-record")
    normalize_compare.add_argument("--a", required=True)
    normalize_compare.add_argument("--b", required=True)
    normalize_compare.set_defaults(func=cmd_normalize_compare)
    return parser


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
