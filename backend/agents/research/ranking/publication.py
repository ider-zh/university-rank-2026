"""Commit an immutable offline result, then atomically replace only its numeric status pointer."""

import re
from datetime import datetime

from backend.ranking.rosters.roster_client import decode, require
from ..store import digest
from .acquire import exclusive, save_json
from .freeze import freeze
from .settlement import TERMINAL


def epoch(ts):
    return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp())


def metrics_snapshot(result, source, audit=None):
    """Numeric whitelist. Never expose titles, URLs, run identifiers or exception text."""
    s = result["summary"]
    states = s["outcomes"]
    totals = s["schoolStatus"]
    absent = s["absence"]
    groups = s["submission"]
    by_hour = {}

    def bucket(at):
        return by_hour.setdefault(at // 3600, [0, 0, 0])

    steps = [step for row in result["schools"] for step in row["results"]]
    for step in steps:
        if step["state"] in TERMINAL:
            bucket(epoch(step["ended"]))[0] += 1
    for rec in source["records"]:
        session = rec["session"]
        if not session or not rec["meter"]:
            continue
        calls = list(rec["meter"].values())
        target = bucket(epoch(session["ended"]))
        target[1] += len(calls)
        target[2] += sum(c["input"] + c["output"] for c in calls)
    faults = s["unresolvedByStage"]
    counts = {
        "schools": s["schools"],
        "metrics": s["metrics"],
        "total": s["total"],
        "completed": s["effective"],
        "submitted": states["submitted"],
        "noData": states["no_data"],
        "failed": states["failed"],
        "waiting": states["retry"],
        "blocked": states["blocked"],
        "pending": states["pending"],
        "active": states["running"],
        "unresolved": states["execution_unknown"],
        "completeSchools": totals["complete"],
        "partialSchools": totals["partial"],
        "unresolvedSchools": totals["unresolved"],
        "pendingSchools": totals["pending"],
        "schoolNotFound": absent["school_not_found"],
        "metricNotFound": absent["metric_not_found"],
        "periodNotFound": absent["period_not_found"],
        "scopeNotFound": absent["scope_not_found"],
        "candidates": groups.get("candidate", 0),
        "held": s["held"],
        "leads": s["leads"],
        "approved": s["approved"],
        "revoked": s["revoked"],
        "inReview": states["submitted"] - groups.get("candidate", 0),
        "events": s["events"],
        "recovered": s["recovered"],
        "searchIssues": faults.get("search", 0),
        "readIssues": faults.get("fetch", 0) + faults.get("download", 0),
        "parseIssues": faults.get("parse", 0) + faults.get("extract", 0) + faults.get("validate", 0),
        "runtimeIssues": faults.get("harness", 0)
        + faults.get("skill", 0)
        + faults.get("persist", 0)
        + faults.get("project", 0),
        "gatewayIssues": faults.get("model", 0) + faults.get("gateway", 0),
        "requests": s["requests"],
        "verified": s["verified"],
        "tokens": s["tokens"],
        "modelSchools": s["billableSessions"],
        "directInputs": s["directFields"],
        "webSteps": s["webSteps"],
        "progressAt": max(epoch(t["ended"]) for t in steps),
    }
    if audit is not None:
        keep = sum(d["decision"] == "retain_archived_input" for d in audit["decisions"])
        missing = sum(d["decision"] == "preserve_missing" for d in audit["decisions"])
        require(
            keep + missing == 3 * s["schools"]
            and audit["originalDigest"] == audit["afterDigest"]
            and not audit["recalculated"]
            and not audit["eligibilityChanges"],
            "scoring input mismatch",
        )
        counts.update(
            baselineRetained=keep,
            baselineMissing=missing,
            scoreRows=audit["archivedScores"],
            scoreChanges=audit["scoreChanges"],
            rankChanges=audit["rankChanges"],
        )
    require(
        sum(
            counts[k]
            for k in ("searchIssues", "readIssues", "parseIssues", "runtimeIssues", "gatewayIssues")
        )
        + counts["recovered"]
        == counts["events"],
        "issue coverage",
    )
    require(
        not counts["active"]
        and not counts["pending"]
        and not counts["unresolved"]
        and counts["requests"] == counts["verified"],
        "snapshot not final",
    )
    return {
        "schema": "research.ranking.operations/2",
        "order": result["order"],
        "selection": result["selection"],
        "result": digest(result),
        "counts": counts,
        "hours": [[k, *v] for k, v in sorted(by_hour.items())],
    }


def export(root, expected=None):
    """Run locally on the sealed batch. An offline replay never calls a provider."""
    from .inbox import calculate, replay
    from .incidents import capture

    with exclusive(root):
        with capture(root, "validate", "read-receipts"):
            source = freeze(root)
            patches = (
                decode((root / "corrections.json").read_bytes())
                if (root / "corrections.json").exists()
                else {}
            )
            base = decode((root / "baseline.json").read_bytes())
        with capture(root, "validate", "evaluate"):
            docs = calculate(source, patches, base)
            publication = docs["counts"]
            fingerprint = digest(docs)
            if expected is not None:
                require(
                    not any(r["session"]["execution"].get("simulated") for r in source["records"]),
                    "simulation cannot publish",
                )
                require(
                    re.fullmatch("[a-f0-9]{64}", expected) and fingerprint == expected, "unverified release"
                )
        path = root / "exports" / fingerprint
        with capture(root, "persist", "export", ref=fingerprint):
            for name, doc in docs.items():
                file = path / (name + ".json")
                if file.exists():
                    require(decode(file.read_bytes()) == doc, "export drift")
                else:
                    save_json(file, doc)
            replay(path)
        record = {"snapshot": fingerprint, "counts": publication["counts"], "published": False}
        if expected is not None:
            with capture(root, "project", "publish-counts", ref=fingerprint):
                file = root / "operations.json"
                status = {"summary": publication, "digest": digest(publication)}
                if file.exists():
                    require(decode(file.read_bytes()) == status, "status revision changed")
                else:
                    save_json(file, status)
                record["published"] = True
        return record
