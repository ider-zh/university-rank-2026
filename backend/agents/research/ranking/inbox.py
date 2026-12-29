"""Offline intake for sealed ranking snapshots, before opening any legacy catalog."""

from collections import Counter
from pathlib import Path

from backend.ranking.rosters.roster_client import decode
from ..store import digest
from .contract import DEFS, expect, validate_observation
from .publication import metrics_snapshot
from .selector import compare_baseline
from .settlement import settle_batch
from .triage import index, inspect_incident, session_usage


def crosswalk(result):
    """Produce a self-contained reference set for draft consumers.

    Outcome counts still cover every metric. A submitted extension metric
    stays in the v2 sidecar if its observation has no lossless draft mapping.
    """
    tasks = []
    sidecar = []
    records = []
    for school in result["schools"]:
        for o in school["observations"]:
            validate_observation(o)
        tasks.extend(school["tasks"])
        known = {r["id"]: r for r in school["compat"] if r["kind"] == "Observation"}
        runs = {r["task_id"]: r for r in school["compat"] if r["kind"] == "Run"}
        emitted = set()
        for task, field in zip(school["tasks"], school["results"], strict=True):
            qid = school["qid"]
            expect(task["id"] == field["taskId"] and field["qid"] == qid, "draft-link")
            run = runs.get(task["id"])
            if not run or not set(run["result_ids"]) <= known.keys():
                sidecar.append(task["id"])
                continue
            records.extend([task, run])
            emitted.update(run["result_ids"])
        evidence = {ev for key in emitted for ev in known[key]["evidence_ids"]}
        records.extend(
            r
            for r in school["compat"]
            if (r["kind"] == "Evidence" and r["id"] in evidence)
            or (r["kind"] == "Review" and r["candidate_id"] in emitted)
            or (r["kind"] == "Observation" and r["id"] in emitted)
        )
    expect(
        len(tasks) == len(DEFS) * len(result["schools"]) == len({i["id"] for i in tasks}),
        "incomplete crosswalk",
    )
    expect(len(records) == len({i["id"] for i in records}), "duplicate draft record")
    return {"records": records, "nativeOnly": sidecar, "counts": dict(Counter(r["kind"] for r in records))}


def calculate(source, patches, base):
    result = settle_batch(source, patches)
    fields = [f for s in result["schools"] for f in s["results"]]
    audit = compare_baseline(base, source["selection"], fields)
    result["repairs"] = index(result)
    counts = metrics_snapshot(result, source, audit)
    draft = crosswalk(result)
    return {
        "source": source,
        "corrections": patches,
        "baseline": base,
        "results": result,
        "scoring": audit,
        "counts": counts,
        "bridge": draft,
    }


def replay(folder, *, incident=None, repairs=False):
    """All seven files are mandatory. Pin the expected digest via the folder name."""
    path = Path(folder).resolve(strict=True)

    def read(name):
        f = path / (name + ".json")
        expect(f.is_file() and f.resolve() == f and f.stat().st_size < 32_000_000, "bad artifact")
        return decode(f.read_bytes())

    docs = calculate(read("source"), read("corrections"), read("baseline"))
    expect(
        path.name == digest(docs) and all(digest(read(k)) == digest(v) for k, v in docs.items()),
        "snapshot mismatch",
    )
    record = {
        "state": "verified",
        "snapshot": path.name,
        "coverage": docs["counts"]["counts"],
        "webRequestsAdded": 0,
        "modelRequestsAdded": 0,
        "factsWritten": 0,
    }
    if incident is not None:
        detail = inspect_incident(docs["results"], incident)
        event = detail.get("event", detail)
        receipt = next(r for r in docs["source"]["records"] if r["row"]["qid"] == event["qid"])
        usage = session_usage(receipt)
        expect(event.get("session") == usage["session"], "incident session")
        record["incident"] = detail
        record["sessionUsage"] = usage
    if repairs:
        record["repairs"] = docs["results"]["repairs"]
    return record
