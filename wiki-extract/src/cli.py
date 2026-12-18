"""Command-line entry point: python -m src.cli <command> ..."""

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
    OpenCodeExtractionAdapter,
    RateLimiter,
    Replay220Adapter,
)
from .pipeline import canonical_bytes, run_pipeline, sha256_bytes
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
    if args.extractor != "opencode" or any(not item.get("expected_name") or not item.get("reason")
                                              or not item.get("forced_primary_language") for item in obj["items"]):
        raise ValueError("live runs require opencode, expected_name and a justified primary language")
    if any(set(i.get("revisions", {})) != {"en", i["forced_primary_language"]} for i in obj["items"]):
        raise ValueError("pin each selected live revision")
    return Http220Adapter(base_url=args.base_url, limiter=limiter,
                          pins={i["qid"]: i.get("revisions", {}) for i in obj["items"]})


def _extractor(args) -> object:
    if args.extractor == "fixture":
        return FixtureExtractionAdapter()
    replay = hasattr(args, "source_cache")
    return OpenCodeExtractionAdapter(cache=Path(args.source_cache) if replay else Path(args.out) / "cache",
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
    if manifest["adapter_versions"]["extraction"] == OpenCodeExtractionAdapter.version:
        args.extractor = "opencode"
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
    if args.extractor == "opencode":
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
                "outcome": c["outcome"], "evidence_status": c["evidence_status"],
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run extraction against a 220 adapter")
    run.add_argument("--input", required=True)
    run.add_argument("--adapter", choices=["fixture", "http"], default="fixture")
    run.add_argument("--fixture", help="fixture responses JSON (fixture adapter)")
    run.add_argument("--base-url", help="220 base URL (http adapter; or UNIRANK_220_BASE_URL)")
    run.add_argument("--extractor", choices=["fixture", "opencode"], default="fixture")
    run.add_argument("--out", required=True)
    run.add_argument("--no-resume", action="store_true")
    run.set_defaults(func=cmd_run)

    replay = sub.add_parser("replay", help="offline replay from a run cache")
    replay.add_argument("--input", required=True)
    replay.add_argument("--source-cache", required=True)
    replay.add_argument("--extractor", choices=["fixture", "opencode"], default="fixture")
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
    tags.add_argument("--dictionary", default="fixtures/tags/label-dictionary.json")
    tags.add_argument("--examples", default="fixtures/tags/validation-examples.jsonl")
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
    return parser


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(args.func(args))


if __name__ == "__main__":
    main()
