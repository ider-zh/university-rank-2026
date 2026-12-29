"""Profile generation, replay and roster reconciliation."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from backend.pipelines.wiki.status_events import flush_usage
from . import FIXED_QIDS, PRIORITY_QIDS
from .pipeline import SchoolPipeline, write_json
from .roster import (
    build_batch_plan,
    load_ranking,
    reconcile_fixed_batch,
    reconcile_site_manifest,
)
from .session import ModelLease, ProfileSession


def _qid_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [q.strip() for q in value.split(",") if q.strip()]


def _overrides(values: list[str] | None) -> dict[str, str]:
    out = {}
    for item in values or []:
        if "=" not in item:
            raise SystemExit(f"--primary expects QID=lang, got {item!r}")
        qid, lang = item.split("=", 1)
        out[qid.strip()] = lang.strip()
    return out


def _roots(args):
    backend_root = getattr(args, "backend_root", ".") or "."
    public_root = Path(getattr(args, "public_root", None) or (Path(backend_root) / "public"))
    evidence_root = Path(getattr(args, "evidence_root", None) or (Path(backend_root) / "evidence"))
    state_root = Path(getattr(args, "state_root", None) or (Path(backend_root) / "runtime" / "state"))
    return state_root, public_root, evidence_root


def cmd_reconcile(args) -> int:
    roster = load_ranking(args.ranking)
    report = reconcile_fixed_batch(roster)
    site = reconcile_site_manifest(roster, args.site_manifest)
    report["site_catalog"] = site
    _, _, evidence_root = _roots(args)
    out = Path(args.out) if args.out else (evidence_root / roster.release / "roster-reconciliation.json")
    write_json(out, report)
    print(
        json.dumps(
            {
                "release": report["release"],
                "missing": report["missing_from_ranking"],
                "not_eligible": report["not_eligible"],
                "mismatches": len(report["mismatches"]),
                "out": str(out),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if not report["not_eligible"] else 2


def cmd_plan(args) -> int:
    roster = load_ranking(args.ranking)
    _, _, evidence_root = _roots(args)
    plan = build_batch_plan(
        roster, overrides=_overrides(args.primary), fixed_qids=FIXED_QIDS, priority_qids=PRIORITY_QIDS
    )
    out = Path(args.out) if args.out else (evidence_root / roster.release / "batch-plan.json")
    write_json(out, plan)
    print(
        json.dumps(
            {
                "release": plan["release"],
                "eligible_total": plan["eligible_total"],
                "excluded_total": plan["excluded_total"],
                "primary_language_counts": plan["primary_language_counts"],
                "fixed": len(plan["fixed_qids"]),
                "priority": plan["priority_qids"],
                "out": str(out),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_run(args) -> int:
    roster = load_ranking(args.ranking)
    state_root, public_root, evidence_root = _roots(args)
    qids = _qid_list(args.qids)
    if args.priority:
        qids = PRIORITY_QIDS
    elif args.fixed:
        qids = FIXED_QIDS
    if args.limit:
        qids = qids[: args.limit]
    if not qids:
        raise SystemExit("choose --qids, --priority or --fixed")

    lease = None if args.no_lease else ModelLease(args.lease_path or state_root / "model.lock")

    def factory():
        if args.replay:
            # Replay never calls the model: cached turns are required; an
            # uncached turn is an error rather than a cloud fallback.
            class _NoLive(ProfileSession):
                def start(self, *a, **k):
                    raise RuntimeError("replay mode: uncached draft turn")

                def continue_turn(self, *a, **k):
                    raise RuntimeError("replay mode: uncached translation turn")

            return _NoLive()
        return ProfileSession(lease=lease)

    pipe = SchoolPipeline(
        roster,
        state_dir=state_root,
        public_root=public_root,
        evidence_root=evidence_root,
        session_factory=factory,
        replay=args.replay,
        primary_overrides=_overrides(args.primary),
        old_site_dir=args.old_site_dir,
        release=args.release,
    )
    status = pipe.run_batch(qids, force=args.force)
    if not args.replay:
        flush_usage()
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0 if status["counts"].get("exported", 0) == len(qids) else 1


def cmd_compare_old(args) -> int:
    roster = load_ranking(args.ranking) if args.ranking else None
    release = args.release or (roster.release if roster else None)
    if not release:
        raise SystemExit("--release or --ranking required")
    _, public_root, evidence_root = _roots(args)
    pipe = SchoolPipeline(
        roster,
        state_dir=Path(args.state_root or "./runtime/state"),
        public_root=public_root,
        evidence_root=evidence_root,
        session_factory=lambda: None,
        old_site_dir=args.old_site_dir,
        release=release,
    )
    written = []
    for qid in _qid_list(args.qids):
        doc_path = public_root / "school-profiles" / "v1" / release / f"{qid}.json"
        if not doc_path.is_file():
            print(f"skip {qid}: no public document")
            continue
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
        comparison = pipe.compare_old(qid, doc)
        if not comparison:
            print(f"skip {qid}: no old profiles under {args.old_site_dir}")
            continue
        out = evidence_root / release / "comparison" / f"{qid}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(comparison, encoding="utf-8")
        written.append(str(out))
    print(json.dumps({"written": written}, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args) -> int:
    _, _, evidence_root = _roots(args)
    roster = load_ranking(args.ranking) if args.ranking else None
    release = args.release or (roster.release if roster else None)
    if not release:
        raise SystemExit("--release or --ranking required")
    p = evidence_root / release / "run-status.json"
    if not p.is_file():
        print(f"no run status at {p}")
        return 1
    print(p.read_text(encoding="utf-8"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="school_profile")
    p.add_argument("--backend-root", default=os.getenv("UNIRANK_DATA_ROOT", "."))
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("reconcile")
    r.add_argument("--ranking", required=True)
    r.add_argument("--site-manifest")
    r.add_argument("--evidence-root")
    r.add_argument("--out")
    r.set_defaults(func=cmd_reconcile)

    plan = sub.add_parser("plan")
    plan.add_argument("--ranking", required=True)
    plan.add_argument("--evidence-root")
    plan.add_argument("--out")
    plan.add_argument("--primary", action="append", default=[])
    plan.set_defaults(func=cmd_plan)

    run = sub.add_parser("run")
    run.add_argument("--ranking", required=True)
    run.add_argument("--qids")
    run.add_argument("--priority", action="store_true")
    run.add_argument("--fixed", action="store_true")
    run.add_argument("--limit", type=int)
    run.add_argument(
        "--force",
        action="store_true",
        help="bypass exported skip; cached turns are still reused when valid",
    )
    run.add_argument("--release")
    run.add_argument("--state-root")
    run.add_argument("--public-root")
    run.add_argument("--evidence-root")
    run.add_argument("--old-site-dir")
    run.add_argument("--primary", action="append", help="QID=lang override", default=[])
    run.add_argument("--replay", action="store_true")
    run.add_argument("--no-lease", action="store_true")
    run.add_argument("--lease-path")
    run.set_defaults(func=cmd_run)

    c = sub.add_parser("compare-old")
    c.add_argument("--ranking")
    c.add_argument("--release")
    c.add_argument("--qids", required=True)
    c.add_argument("--state-root")
    c.add_argument("--public-root")
    c.add_argument("--evidence-root")
    c.add_argument("--old-site-dir", required=True)
    c.set_defaults(func=cmd_compare_old)

    s = sub.add_parser("status")
    s.add_argument("--ranking")
    s.add_argument("--release")
    s.add_argument("--evidence-root")
    s.set_defaults(func=cmd_status)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
