"""Resolve every (seed, metric, reporting period, scope) independently."""

import re
from collections import Counter

from ..store import digest
from .context import attach
from .contract import (
    ABSENCE,
    OUTCOMES,
    SCALES,
    WORD_RAW,
    Invalid,
    draft,
    expect,
    observation,
    policy_key,
    run_record,
    task_record,
    validate_observation,
)
from .evidence import DEFS, METRICS, RULES, TARGET, clean_text
from .financial import fallback
from .inference import ARCHIVED_SKILL, SKILL, checked_meter, specification
from .scan import observations as read_grid
from .selection import validate
from .sources import LOOKUPS, validate_sources
from .tables import read_tables

TERMINAL = {"submitted", "no_data"}
RUNTIME_STATES = {"pending", "running", "blocked", "retry", "failed", "execution_unknown"}
STEP_STAGES = {
    "search",
    "fetch",
    "download",
    "parse",
    "extract",
    "harness",
    "skill",
    "model",
    "gateway",
    "validate",
    "persist",
    "project",
}
CAUSE_RANK = {"execution_unknown": 0, "blocked": 1, "failed": 2, "retry": 3, "running": 4, "pending": 5}


def issue(
    qid,
    stage,
    code,
    *,
    step,
    attempt,
    start,
    end,
    link=None,
    recovered=None,
    status=None,
    metrics=(),
    resolution="failed",
    extra=None,
):
    expect(stage in STEP_STAGES, "stage")
    key = "err." + digest([qid, stage, code, step, attempt, link])
    return {
        "id": key,
        "qid": qid,
        "stage": stage,
        "code": code,
        "attempt": attempt,
        "stepId": step,
        "started": start,
        "ended": end,
        "status": status,
        "evidenceDigest": link,
        "metrics": sorted(metrics),
        "disposition": "recovered" if recovered else resolution,
        "recovery": recovered,
        "diagnostics": extra or {},
    }


def group(metric):
    return "finance" if metric.startswith("finance.") else "people"


def applies(step, m):
    return step["group"] in ("both", group(m))


def web_issues(record):
    out = []
    for p in record["steps"]:
        if not p.get("code"):
            continue
        details = {
            k: p[k]
            for k in (
                "source",
                "action",
                "recordId",
                "inputDigest",
                "engine",
                "language",
                "attempts",
                "error",
                "frames",
                "elapsedMs",
                "status",
                "bytes",
                "reference",
                "recoveredAt",
            )
        }
        out.append(
            issue(
                record["row"]["qid"],
                p["stage"],
                p["code"],
                step=p["stepId"],
                attempt=p["attempt"],
                start=p["started"],
                end=p["ended"],
                status=p["status"],
                link=p["responseDigest"],
                recovered=p["recovery"],
                resolution=p["resolution"],
                metrics=[m for m in DEFS if applies(p, m)],
                extra=details,
            )
        )
    return out


def evidence_index(record):
    packet = record["evidence"]["packet"]
    index = {d["id"]: d for d in record["evidence"]["documents"]}
    return {clip["id"]: index[clip["document"]] for clip in packet["blocks"]}


def session_state(record):
    rec = record["session"]
    if not rec:
        return "pending", "pending.not-started"
    ex = rec["execution"]
    if ex["state"] == "execution_unknown" or ex.get("requests") and not record.get("meter"):
        return "execution_unknown", "gateway.unreconciled"
    if ex.get("requests"):
        expect(
            checked_meter(
                ex,
                [
                    f"{key}|2|{m['input']}|{m['output']}|{m['quota']}|{m['seconds']}|{m.get('stream', 'ok')}"
                    for key, m in record["meter"].items()
                ],
            )
            == record["meter"],
            "meter mismatch",
        )
    else:
        expect(not record["meter"], "unexpected metering")
    if ex["state"] == "error":
        return "failed", ex["reason"]
    if ex["state"] == "skipped":
        expect(not record["evidence"]["canRead"] and not ex.get("requests"), "invalid-skip")
        return "ok", "no-eligible-passage"
    expect(
        ex["state"] == "completed"
        and ex.get("requests")
        and ex["skill"]
        and ex["trace"]["loaded_before_read"]
        and len(ex["calls"]) == 1
        and ex["calls"][0]["task"] == digest(record["evidence"]["packet"]),
        "invalid-session",
    )
    return "ok", "model-read"


def validate_record(record, batch, mapping):
    row = record["row"]
    q = row["qid"]
    ev = record["evidence"]
    expect(
        row == batch["schools"][row["position"] - 1]
        and mapping["qid"] == q == ev["packet"]["qid"]
        and ev["selection"] == batch["selectionSha256"]
        and ev["sourcePlan"] == digest(LOOKUPS)
        and ev["metrics"] == digest(METRICS)
        and ev["rules"] == RULES
        and ev["packet"]["target"] == TARGET
        and ev["packet"]["scope"] == mapping["scope"],
        "record-binding",
    )
    packet = ev["packet"]
    expect(
        packet["name"] == row["title"]
        and packet["aliases"] == row["aliases"][:4]
        and ev["canRead"] is any(b["kind"] == "body" for b in packet["blocks"]),
        "packet-binding",
    )
    steps = {p["stepId"]: p for p in record["steps"]}
    docs = {d["id"]: d for d in ev["documents"]}
    expect(len(docs) == len(ev["documents"]), "duplicate-document")
    for doc in docs.values():
        p = steps.get(doc["step"])
        expect(p is not None and p.get("qid", q) == q, "step-binding")
        expect(
            p["action"] != "search"
            and p["label"] == doc["id"]
            and p["resolution"] == "ok"
            and p["status"] == 200
            and p["responseDigest"] == doc["sha256"]
            and p["textDigest"]
            and (p["action"] == "download" or p["textDigest"] == doc["textRef"]),
            "document-binding",
        )
    for i, b in enumerate(packet["blocks"], 1):
        expect(
            b["id"] == "s" + str(i)
            and b["document"] in docs
            and b["kind"] in {"cover", "body"}
            and type(b["offset"]) is int
            and b["offset"] >= 0
            and 1 <= b["page"] <= docs[b["document"]]["pageCount"]
            and b["text"].strip(),
            "block-binding",
        )
    if record["session"]:
        req = record["session"]
        expect(
            req["spec"]["qid"] == q
            and req["spec"]["evidence"] == digest(ev)
            and req["spec"]["selection"] == ev["selection"]
            and req["spec"]["skill"] in (ARCHIVED_SKILL, SKILL)
            and req["key"] == digest(req["spec"]),
            "session-binding",
        )
        if "runtime" in req["spec"]:
            archived = req["spec"]["skill"] == ARCHIVED_SKILL
            expect(req["spec"] == specification(row, ev, archived=archived)[1], "agent version")
            ex = req["execution"]
            if ex["state"] == "completed":
                expect(
                    len(ex["requests"]) == 2
                    and ex["calls"][0]["tool"] == "read_school_packet"
                    and ex["calls"][0]["state"] == "ok",
                    "agent tool trace",
                )
        else:
            expect(req["spec"]["skill"] == ARCHIVED_SKILL, "legacy skill")
        if req["execution"].get("result"):
            expect(req["execution"]["result"]["qid"] == q, "cross-school result")
    labels = [x["label"] for x in record["steps"]]
    expect(
        len(labels) == len(set(labels)) and len({x["stepId"] for x in record["steps"]}) == len(labels),
        "duplicate-source",
    )
    must = {
        "search-people",
        "search-finance",
        *["source-" + str(k + 1) for k in range(len(mapping["sources"]))],
    }
    if row["websites"]:
        must.add("home")
    expect(must <= set(labels), "required-source-absent")
    for k in ("finance", "people"):
        step = next(s for s in record["steps"] if s["label"] == "search-" + k)
        expect(step["action"] == "search" and step["group"] == k, "group-binding")
    for p in record["steps"]:
        expect(
            p["group"] in {"finance", "people", "both"}
            and p["resolution"] in {"ok", "no-results", "blocked", "retry", "failed"},
            "source-status",
        )
        if p["resolution"] in {"ok", "no-results"}:
            expect(
                p["status"] == 200
                and p["textDigest"]
                and p["responseDigest"]
                and (
                    p["action"] == "search"
                    or p["resolution"] == "ok"
                    and p["responseDigest"] in {d["sha256"] for d in docs.values()}
                ),
                "source-body",
            )
            expect(not p["code"] or p["recovery"], "source-recovery")
        else:
            expect(p["code"] and not p["recovery"], "source-failure")
    expect(set(record["identified"]) <= {d["id"] for d in ev["documents"]}, "identity-doc")


def proof(record, metric):
    row = record["row"]
    routes = [s for s in record["steps"] if applies(s, metric)]
    searches = [s for s in routes if s["action"] == "search"]
    all_search = [s for s in record["steps"] if s["action"] == "search"]
    recognised = bool(record["identified"])
    # A missing website is not proof. A single miss or a timeout never closes a school.
    # A positive institution document plus a targeted search can close a metric.
    missing_institution = (
        not recognised
        and not row["websites"]
        and not record["evidence"]["documents"]
        and len({s["inputDigest"] for s in all_search}) >= 2
        and all(s["resolution"] in {"ok", "no-results"} and s.get("matched") == 0 for s in all_search)
        and any(s["resolution"] == "no-results" for s in all_search)
    )
    required = list(routes if recognised else record["steps"])
    evidence = all(
        s["resolution"] in {"ok", "no-results"}
        and s["responseDigest"]
        and s["status"] == 200
        and (
            s["action"] != "search"
            or (
                s["resolution"] == "no-results"
                and s["resultCount"] == 0
                or s["resolution"] == "ok"
                and s["resultCount"] > 0
            )
        )
        for s in required
    )
    complete = bool(evidence and searches and (recognised or missing_institution))
    if missing_institution:
        searches = all_search
    return {
        "complete": complete,
        "schoolFound": recognised,
        "schoolSearched": missing_institution,
        "required": [s["stepId"] for s in required],
        "searches": len(searches),
        "noResults": sum(s["resolution"] == "no-results" for s in searches),
        "documents": len(record["evidence"]["documents"]),
        "subjectDocuments": record["identified"],
        "windows": record["evidence"]["totalWindows"],
        "selectedBlocks": len(record["evidence"]["packet"]["blocks"]),
    }


def validate_proposals(record, patches=None):
    """Validate each model suggestion against the exact source. Never trust model absence."""
    q = record["row"]["qid"]
    session = record["session"]
    if not session or session["execution"]["state"] != "completed":
        return [], []
    ex = session["execution"]
    packet = record["evidence"]["packet"]
    docs = evidence_index(record)
    out = {}
    issues = []
    rows = ex["result"]["rows"]
    # Offline evidence corrections remain distinct from the original model answer.
    for i, raw in enumerate(rows):
        m = raw.get("metric") if isinstance(raw, dict) else None
        targets = [m] if type(m) is str and m in DEFS else list(DEFS)
        key = digest([q, ex["answer_sha256"], i, raw])
        entry = (patches or {}).get(key)
        candidate = raw
        problem = None
        try:
            expect(type(raw) is dict and type(raw.get("block")) is str and raw["block"] in docs, "block")
            expect(docs[raw["block"]]["id"] in record["identified"], "source-identity")
            obj = validate_observation(observation(raw, docs[raw["block"]], packet))
        except Invalid as exc:
            problem = exc.code
            obj = None
        if (
            problem in {"scale", "unanchored-number", "unanchored-quote", "number-format", "types"}
            and not entry
            and type(raw) is dict
            and type(raw.get("block")) is str
            and raw["block"] in docs
            and type(raw.get("quote")) is str
        ):
            corrected = dict(raw)
            changes = []
            if type(raw.get("scale")) is str and raw["scale"] in {str(i) for i in SCALES}:
                corrected["scale"] = int(raw["scale"])
                changes.append("integer-scale")
            for name in ("raw", "period"):
                if type(raw.get(name)) is int and raw[name] >= 0:
                    corrected[name] = str(raw[name])
                    changes.append("text-" + name)
            segment = clean_text(next(b["text"] for b in packet["blocks"] if b["id"] == raw["block"]))
            quotation = clean_text(raw["quote"])
            if quotation and quotation not in segment:
                transform = str.maketrans("‘’“”", "''\"\"")
                keyquote = quotation.translate(transform)
                canonical = segment.translate(transform)
                if canonical.count(keyquote) == 1:
                    a = canonical.index(keyquote)
                    corrected["quote"] = segment[a : a + len(keyquote)]
                    changes.append("literal-punctuation")
            if m == "students.headcount" and corrected.get("scale") == 1:
                words = list(WORD_RAW.finditer(corrected["quote"]))
                if len(words) == 1 and not re.search(r"\d", corrected["quote"]):
                    corrected["raw"] = words[0][1]
                    changes.append("independent-word-count")
            if changes:
                try:
                    obj = validate_observation(observation(corrected, docs[raw["block"]], packet))
                    entry = {
                        "qid": q,
                        "metric": m,
                        "original": digest(raw),
                        "proposal": corrected,
                        "reason": "+".join(changes),
                    }
                except Invalid:
                    obj = None
        if entry:
            expect(
                entry["qid"] == q and entry["metric"] == m and entry["original"] == digest(raw),
                "correction key",
            )
            problem = problem or "context"
            candidate = entry.get("proposal")
            obj = None
            if candidate is not None:
                revised = candidate.get("metric")
                table_pair = (
                    m == "faculty.headcount"
                    and revised == "faculty.full_time"
                    and "專任教師(含教官)總數" in candidate.get("quote", "")
                    and raw.get("raw") == candidate.get("raw")
                )
                expect(
                    (revised == m or table_pair)
                    and candidate["block"] in docs
                    and docs[candidate["block"]]["id"] in record["identified"],
                    "correction-scope",
                )
                if table_pair:
                    targets.append(revised)
                obj = validate_observation(observation(candidate, docs[candidate["block"]], packet))
        if problem:
            issues.append(
                issue(
                    q,
                    "validate",
                    "validate." + problem,
                    step=key,
                    attempt=1,
                    start=session["started"],
                    end=session["ended"],
                    link=digest(raw),
                    metrics=targets,
                    recovered=entry["reason"] if entry else None,
                    extra={"answer": ex["answer_sha256"], "row": i},
                )
            )
        if obj:
            obj = attach(record, obj)
            out[obj["id"]] = obj
    return list(out.values()), issues


def field_status(coverage, execution, observations, errors):
    """Accept complete individual fields even if other groups fail."""
    state, reason = execution
    if state in {"pending", "running", "execution_unknown"}:
        return state, reason, []
    usable = [
        o
        for o in observations
        if not set(o["flags"]).intersection(
            {
                "projection",
                "wrong-population",
                "faculty-subset",
                "fte-headcount",
                "instruction-included",
                "stock-not-shown",
                "budget-mix",
                "outside-period",
                "period-missing",
                "label-outside-quote",
                "currency-unverified",
                "scale-uncertain",
                "initial-allocation",
            }
        )
    ]
    if usable:
        # Keep every observation at the same reporting date. Never majority-vote a conflict.
        year = max(o["period"]["endYear"] for o in usable)
        latest = [o for o in usable if o["period"]["endYear"] == year]
        values = {
            digest(
                [
                    o["value"],
                    o["unit"],
                    o["currency"],
                    {k: v for k, v in o["period"].items() if k != "source"},
                    o["quality"],
                ]
            )
            for o in latest
        }
        if (
            len({flag for o in latest for flag in o["flags"] if flag.startswith("military-instructors-")})
            > 1
        ):
            why = "review_scope_or_precision"
        elif len(values) > 1:
            why = "review_conflict"
        elif all(o["value"] is None for o in latest):
            why = "disclosed_missing"
        elif any(o["flags"] for o in latest):
            why = "review_scope_or_precision"
        else:
            why = "candidate"
        return "submitted", why, latest
    if state == "failed":
        return state, reason, []
    failures = [v for v in errors if v["disposition"] in RUNTIME_STATES]
    if failures:
        fault = min(failures, key=lambda x: CAUSE_RANK[x["disposition"]])
        return fault["disposition"], fault["code"], []
    if not coverage["complete"]:
        return "blocked", "identity_or_coverage_unresolved", []
    if coverage["schoolSearched"]:
        return "no_data", "school_not_found", []
    if any("period-missing" in o["flags"] or "outside-period" in o["flags"] for o in observations):
        return "no_data", "period_not_found", []
    if observations:
        if all(
            set(o["flags"]).intersection(
                {
                    "projection",
                    "faculty-subset",
                    "fte-headcount",
                    "wrong-population",
                    "instruction-included",
                    "budget-mix",
                }
            )
            for o in observations
        ):
            return "no_data", "scope_not_found", []
        return "blocked", "source_needs_review", []
    return "no_data", "metric_not_found", []


def checkpoint(stage, state):
    if state == "recovered":
        return "retained_receipt"
    if state == "execution_unknown":
        return "reconcile_request"
    if state == "blocked":
        return "inspect_access_or_identity"
    if stage in {"search", "fetch", "download"}:
        return "check_source_then_retry_only_this_request"
    if stage in {"parse", "validate", "extract"}:
        return "replay_saved_evidence"
    if stage in {"persist", "project"}:
        return "resume_from_receipt"
    return "inspect_session_and_meter"


def one_school(batch, record, patches=None):
    row = record["row"]
    q = row["qid"]
    mapping = LOOKUPS["entities"][row["position"] - 1]
    validate_record(record, batch, mapping)
    state = session_state(record)
    observations, problems = validate_proposals(record, patches) if state[0] == "ok" else ([], [])
    errors = web_issues(record) + problems
    session = record["session"]
    deterministic = read_grid(record)
    if deterministic:
        for e in errors:
            if e["stepId"] == record["reading"]["step"] and e["code"] == "parse.ocr-required":
                e.update(recovery="archived-scan-cells/v1", disposition="recovered")
                e["diagnostics"]["receipt"] = digest(record["reading"])
    if state[0] == "failed":
        try:
            deterministic.extend(fallback(record))
        except Invalid as exc:
            errors.append(
                issue(
                    q,
                    "validate",
                    "validate." + exc.code,
                    step=session["key"],
                    attempt=1,
                    start=session["started"],
                    end=session["ended"],
                    link=session["spec"]["evidence"],
                    metrics=[m for m in DEFS if group(m) == "finance"],
                )
            )
    if state[0] in {"failed", "ok"}:
        try:
            deterministic.extend(read_tables(record))
        except Invalid as exc:
            errors.append(
                issue(
                    q,
                    "validate",
                    "validate." + exc.code,
                    step="people." + session["key"],
                    attempt=1,
                    start=session["started"],
                    end=session["ended"],
                    link=session["spec"]["evidence"],
                    metrics=[m for m in DEFS if group(m) == "people"],
                )
            )

    # Prefer the full table over a duplicate proposal for the same cell. Retain the proposal receipt.
    def cell_key(o):
        return (
            o["metric"],
            o["evidence"]["sha256"],
            o["evidence"]["page"],
            digest({k: v for k, v in (o["period"] or {}).items() if k != "source"}),
            o["value"],
            o["unit"],
            o["currency"],
        )

    cells = {cell_key(o) for o in deterministic}
    observations = [o for o in observations if cell_key(o) not in cells] + deterministic
    if state[0] not in {"ok", "pending"} and session:
        ex = session["execution"]
        code = state[1]
        stage = code.split(".")[0]
        errors.append(
            issue(
                q,
                stage if stage in STEP_STAGES else "harness",
                code,
                step=session["key"],
                attempt=1,
                start=session["started"],
                end=session["ended"],
                link=session["spec"]["evidence"],
                metrics=list(DEFS),
                resolution=state[0],
                extra={
                    k: ex.get(k)
                    for k in (
                        "error",
                        "frames",
                        "lastEvent",
                        "requestsStarted",
                        "requestIds",
                        "streamError",
                        "exitCode",
                        "guard",
                        "reconciliation",
                    )
                },
            )
        )
    if session and session["execution"].get("trace", {}).get("errors"):
        ex = session["execution"]
        if ex.get("skill"):
            errors.append(
                issue(
                    q,
                    "skill",
                    "skill.first-load",
                    step=session["key"],
                    attempt=1,
                    start=session["started"],
                    end=session["ended"],
                    link=ex.get("answer_sha256"),
                    metrics=list(DEFS),
                    recovered="same-session-before-read",
                )
            )
    for error in errors:
        error["checkpoint"] = checkpoint(error["stage"], error["disposition"])
        error["retryable"] = error["disposition"] == "retry"
        error["session"] = session["key"] if session else None
        error["release"] = session.get("release") if session else None
        error["ruleVersion"] = RULES
    revision = digest(
        [
            record["evidence"]["sourcePlan"],
            record["evidence"]["sources"],
            record["evidence"]["metrics"],
            record["evidence"]["rules"],
        ]
    )
    results = []
    compat = []
    tasks = []
    for metric in DEFS:
        proof_doc = proof(record, metric)
        related = [v for v in errors if metric in v["metrics"]]
        hints = [o for o in observations if o["metric"] == metric]
        status, why, chosen = field_status(proof_doc, state, hints, related)
        task = policy_key(batch["selectionSha256"], q, metric, mapping["scope"], revision)
        steps = [p for p in record["steps"] if p["stepId"] in proof_doc["required"]]
        spec = task_record(task, q, metric, revision, steps, min(p["started"] for p in steps))
        tasks.append(spec)
        ex = session["execution"] if session else {}
        ends = [p.get("recoveredAt") or p["ended"] for p in steps]
        if session:
            ends.append(session["ended"])
        data = {
            "taskId": task,
            "position": row["position"],
            "qid": q,
            "metric": metric,
            "definition": DEFS[metric]["version"],
            "scope": mapping["scope"],
            "period": TARGET,
            "state": status,
            "reason": why,
            "attempt": 1,
            "observations": sorted({o["id"] for o in chosen}),
            "session": session["key"] if session else task,
            "leads": sorted(o["id"] for o in hints if o not in chosen),
            "errors": [v["id"] for v in related],
            "coverage": proof_doc,
            "model": ex.get("model") or (session["spec"]["model"] if ex.get("requests") else "none"),
            "runtime": session["spec"].get("runtime", "opencode")
            if ex.get("requests") or ex.get("requestsStarted")
            else "web-reader",
            "ended": max(ends),
            "rankingAction": "preserve_existing",
            "adopted": False,
        }
        run = run_record(spec, data)
        if run:
            compat.append(run)
        for o in chosen:
            draft_rows = draft(o, task, data["ended"])
            if draft_rows and not any(v.get("id") == o["id"] for v in compat):
                compat.extend(draft_rows)
        data["route"] = (
            "verified-table" if chosen and all(o in deterministic for o in chosen) else data["runtime"]
        )
        results.append(data)
    return {
        "qid": q,
        "position": row["position"],
        "tasks": tasks,
        "results": results,
        "observations": observations,
        "errors": errors,
        "compat": compat,
        "independentTable": [o["id"] for o in deterministic],
    }


def outcome_group(items):
    good = sum(x["state"] in TERMINAL for x in items)
    if good == len(items):
        return "complete"
    if good:
        return "partial"
    return "pending" if all(x["state"] in {"pending", "running"} for x in items) else "unresolved"


def summarize(rows, source):
    all_fields = [t for row in rows for t in row["results"]]
    counts = Counter(t["state"] for t in all_fields)
    expect(
        sum(counts.values()) == len(rows) * len(DEFS) == len({f["taskId"] for f in all_fields}), "coverage"
    )
    expect(set(counts) <= set(OUTCOMES), "status")
    nulls = Counter(t["reason"] for t in all_fields if t["state"] == "no_data")
    expect(
        set(nulls) <= set(ABSENCE)
        and all(
            t["coverage"]["complete"] and not t["observations"]
            for t in all_fields
            if t["state"] == "no_data"
        ),
        "no-data-proof",
    )
    for f in all_fields:
        if f["state"] != "no_data":
            continue
        proof_doc = f["coverage"]
        if f["reason"] == "school_not_found":
            expect(
                proof_doc["schoolSearched"]
                and not proof_doc["schoolFound"]
                and not proof_doc["subjectDocuments"]
                and proof_doc["documents"] == 0
                and proof_doc["searches"] >= 2
                and proof_doc["noResults"] >= 1,
                "unproved-missing-school",
            )
        else:
            expect(
                proof_doc["schoolFound"]
                and not proof_doc["schoolSearched"]
                and proof_doc["subjectDocuments"]
                and proof_doc["searches"] >= 1,
                "unproved-missing-field",
            )
    coverage = Counter(outcome_group(row["results"]) for row in rows)
    misses = {k: nulls[k] for k in ABSENCE}
    events = [e for row in rows for e in row["errors"]]
    expect(len({e["id"] for e in events}) == len(events), "issue-collision")
    charges = {}
    requests = []
    for row in source:
        if row["session"]:
            requests += row["session"]["execution"].get("requests", [])
        bill = row.get("meter") or {}
        expect(not charges.keys() & bill.keys(), "duplicate-charge")
        charges.update(bill)
    expect(len(requests) == len({r["id_sha256"] for r in requests}), "duplicate-inference")
    quality = Counter(t["reason"] for t in all_fields if t["state"] == "submitted")
    return {
        "schools": len(rows),
        "schoolStatus": {s: coverage[s] for s in ("complete", "partial", "unresolved", "pending")},
        "metrics": len(DEFS),
        "total": len(all_fields),
        "effective": counts["submitted"] + counts["no_data"],
        "outcomes": {k: counts[k] for k in OUTCOMES},
        "absence": misses,
        "submission": dict(quality),
        "observations": sum(len(r["observations"]) for r in rows),
        "held": sum(len(t["observations"]) for t in all_fields),
        "leads": sum(len(t["leads"]) for t in all_fields),
        "approved": 0,
        "revoked": 0,
        "events": len(events),
        "recovered": sum(bool(e.get("recovery")) for e in events),
        "unresolvedByStage": dict(Counter(e["stage"] for e in events if not e.get("recovery"))),
        "faults": dict(Counter(e["code"] for e in events)),
        "directFields": sum(
            DEFS[t["metric"]]["rankingInput"] and t["state"] == "submitted" for t in all_fields
        ),
        "webSteps": sum(len(r["steps"]) for r in source),
        "attempts": sum(len(s["attempts"]) for r in source for s in r["steps"]),
        "billableSessions": sum(
            bool(r["session"] and r["session"]["execution"].get("requests")) for r in source
        ),
        "requests": len(requests),
        "verified": len(charges),
        "quota": sum(v["quota"] for v in charges.values()),
        "tokens": sum(v["input"] + v["output"] for v in charges.values()),
        "money": None,
    }


def settle_batch(source, patches=None):
    batch = validate(source["selection"])
    validate_sources(batch, LOOKUPS)
    expect(
        source["version"] == "research.ranking.receipts/2"
        and source["rules"] == RULES
        and source["dictionary"] == digest(METRICS)
        and source["source"] == digest(LOOKUPS)
        and [r["row"] for r in source["records"]] == batch["schools"],
        "batch binding",
    )
    rows = [one_school(batch, r, patches) for r in source["records"]]
    if patches:
        repaired = {
            item["stepId"]
            for row in rows
            for item in row["errors"]
            if item["stage"] == "validate" and item.get("recovery")
        }
        expect(set(patches) <= repaired, "unused correction")
    return {
        "schema": "research.ranking.result/2",
        "selection": batch["selectionSha256"],
        "order": batch["orderSha256"],
        "inputDigest": digest(source),
        "patchDigest": digest(patches or {}),
        "summary": summarize(rows, source["records"]),
        "schools": rows,
    }
