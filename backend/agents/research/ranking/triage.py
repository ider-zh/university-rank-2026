"""A repair index for operators, derived from the exact same receipts as ranking.

An incident may affect many metric tasks. One repair step should never cause
one dispatch per metric. This module neither fetches data nor calls a model.
"""

from collections import Counter

from ..store import digest
from .contract import expect
from .settlement import TERMINAL


def index(result):
    items = []
    open_tasks = set()
    for school in result["schools"]:
        q = school["qid"]
        fields = school["results"]
        remaining = {f["taskId"]: f for f in fields if f["state"] not in TERMINAL}
        expect(not open_tasks.intersection(remaining), "duplicate pending task")
        open_tasks.update(remaining)
        linked = set()
        for error in school["errors"]:
            key = error["id"]
            related = [f for f in fields if key in f["errors"]]
            expect(
                related
                and all(f["qid"] == error["qid"] == q and f["metric"] in error["metrics"] for f in related),
                "invalid issue link",
            )
            if error["recovery"]:
                continue
            blocked = [f["taskId"] for f in related if f["taskId"] in remaining]
            linked.update(blocked)
            items.append(
                {
                    "id": key,
                    "position": school["position"],
                    "qid": q,
                    "stage": error["stage"],
                    "code": error["code"],
                    "disposition": error["disposition"],
                    "checkpoint": error["checkpoint"],
                    "step": error["stepId"],
                    "evidence": error["evidenceDigest"],
                    "session": error["session"],
                    "pending": blocked,
                    "retained": sum(f["state"] in TERMINAL for f in related),
                    "sourceRetryEligible": bool(
                        error["retryable"] and blocked and error["stage"] in {"search", "fetch", "download"}
                    ),
                    "automaticDispatch": False,
                }
            )
        # Coverage/identity blockers can exist even when every transport succeeded.
        gaps = {}
        for key, field in remaining.items():
            if key in linked:
                continue
            expect(field["state"] == "blocked", "unexplained unresolved outcome")
            gaps.setdefault(field["reason"], []).append(key)
        for reason, ids in gaps.items():
            items.append(
                {
                    "id": "gap." + digest([q, ids, reason]),
                    "position": school["position"],
                    "qid": q,
                    "stage": "coverage",
                    "code": reason,
                    "disposition": "blocked",
                    "checkpoint": "inspect_access_or_identity",
                    "step": None,
                    "evidence": None,
                    "session": remaining[ids[0]]["session"],
                    "pending": ids,
                    "retained": 0,
                    "sourceRetryEligible": False,
                    "automaticDispatch": False,
                }
            )
    expect(len(items) == len({r["id"] for r in items}), "duplicate incident")
    expect({k for r in items for k in r["pending"]} == open_tasks, "incomplete repair index")
    expect(
        sum(x["stage"] != "coverage" for x in items)
        == result["summary"]["events"] - result["summary"]["recovered"],
        "missing open incident",
    )
    return {
        "schema": "research.repair-index/2",
        "uniqueTasks": len(open_tasks),
        "stages": dict(Counter(r["stage"] for r in items)),
        "items": items,
    }


def session_usage(record):
    """Usage belongs to all the school's fields together. Never charge it per incident."""
    job = record.get("session") or {}
    execution = job.get("execution", {})
    calls = execution.get("requests", [])
    meter = record.get("meter") or {}
    keys = [r["id_sha256"] for r in calls]
    started = execution.get("requestsStarted") or len(calls)
    expect(len(keys) == len(set(keys)) and meter.keys() <= set(keys), "unrelated usage")
    complete = started == len(keys) == len(meter) and execution.get("state") != "execution_unknown"
    return {
        "scope": "shared_school_session",
        "session": job.get("key"),
        "state": ("verified" if keys else "not_called") if complete else "unreconciled",
        "started": started,
        "verified": len(meter),
        "tokens": sum(t["input"] + t["output"] for t in meter.values()) if complete else None,
        "quota": sum(t["quota"] for t in meter.values()) if complete else None,
        "money": None,
        "automaticDispatch": False,
    }


def inspect_incident(result, incident):
    """Resolve one public diagnostic key, without revealing raw prompts or exception messages."""
    matches = [(s, e) for s in result["schools"] for e in s["errors"] if e["id"] == incident]
    if not matches:
        gap = [e for e in result["repairs"]["items"] if e["stage"] == "coverage" and e["id"] == incident]
        expect(len(gap) == 1, "unknown incident")
        return gap[0]
    expect(len(matches) == 1, "incident collision")
    school, ev = matches[0]
    public = {k: v for k, v in ev.items() if k != "diagnostics"}
    extra = ev["diagnostics"]
    # Never print URL paths with parameters, the input search string or stack locals.
    trace = {
        k: extra[k]
        for k in (
            "inputDigest",
            "action",
            "engine",
            "language",
            "bytes",
            "recoveredAt",
            "receipt",
            "recordId",
            "answer",
            "row",
            "lastEvent",
            "elapsedMs",
            "requestsStarted",
            "streamError",
            "exitCode",
            "reconciliation",
            "frames",
            "error",
            "guard",
        )
        if k in extra
    }
    return {
        "event": public,
        "trace": trace,
        "fields": [
            {k: f[k] for k in ("taskId", "metric", "state", "reason", "route", "rankingAction")}
            for f in school["results"]
            if incident in f["errors"]
        ],
    }
