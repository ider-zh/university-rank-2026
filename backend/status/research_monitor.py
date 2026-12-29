"""Read local workflow evidence without importing any job runner or sending events."""
from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re


def checked(value):
    if not value:
        raise ValueError("inconsistent workflow evidence")


def integer(n):
    return type(n) is int and 0 <= n < 2 ** 53


def fingerprint(obj):
    return sha256(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                             allow_nan=False).encode()).hexdigest()


def strict(raw):
    def pairs(items):
        value = dict(items)
        checked(len(value) == len(items))
        return value
    return json.loads(raw, object_pairs_hook=pairs)


def bins():
    return [0] * 24


def record(series, now, ended, count=1):
    index = 23 - (now // 3600 - min(now, ended) // 3600)
    if 0 <= index < 24:
        series[index] += count


def pilot(directory):
    # These are the two existing budget_batch.plan pins, not counters.
    schools = strict(Path(os.environ.get("RESEARCH_PILOT_FILE", directory/"pilot25.json")).read_bytes())
    checked(fingerprint(schools) == "35078c8e6ea828a3feb4c7cafa19898c3ffa7a0deb7901f24e26cf8baada5370")
    planned = [dict(metric="school-department-budget", qid=q, version=1, year=y)
               for q in schools for y in (2025, 2026)]
    checked(fingerprint(planned) == "a2ec38499d8a955e1ca7aaff820ba4962705255cdd67b03ca59cd4f8b765fde0")
    return planned, schools


def result_class(job, key, spec, receipt):
    """Review is an independent outcome. Exports may enrich the trace or tool metadata."""
    file = job / "exports" / spec["qid"] / (str(spec["year"]) + ".json")
    if not file.is_file():
        return "unreviewed"
    report = strict(file.read_bytes())
    checked(report["key"] == key and all(report.get(k) == v for k, v in spec.items()))
    checked(all(report["execution"].get(k) == receipt.get(k)
                for k in ("state", "start", "elapsed_s", "requests")))
    verdict = report["review"]["state"]
    checked(verdict in {"candidate", "review"})
    return verdict


def budget(now, directory, plan, records, eligible):
    specs = {fingerprint(s): s for s in plan}
    schools = {row["qid"] for row in plan}
    years = sorted({row["year"] for row in plan})
    checked(len(specs) == len(plan) and all(re.fullmatch("Q[1-9][0-9]*", q) for q in schools))
    checked(all(integer(y) and 1900 <= y <= 2100 for y in years) and years)
    seen, requests = set(), set()
    recent, active, waiting = [], [], []
    states, hourly, usage = Counter(), bins(), bins()
    all_tokens = metered = window_calls = partial = 0
    total_known = True
    for key, raw, expires, result in records:
        spec = strict(raw)
        checked(key == fingerprint(spec) and key not in seen and key in specs and spec == specs[key])
        seen.add(key)
        entry = dict(school=spec["qid"], year=spec["year"])
        record_body = strict(result) if result is not None else {}
        state = record_body.get("state")
        checked(integer(expires) and (result is None or isinstance(state, str)))
        if expires > now and state in {None, "model_dispatch"}:
            active.append(dict(entry, result="running", until=expires))
            continue
        if state is None:
            waiting.append(dict(entry, result="queued"))
            continue
        reason = (record_body.get("issues") or {}).get("opencode") or record_body.get("reason")
        uncertain = reason in {"runtime-unavailable","timeout-no-step-start","timeout-after-step-start"}
        if state in {"model_dispatch","execution_unknown"} or (
                uncertain and record_body.get("reconciliation") != "closed_without_result"):
            states["unresolved"] += 1
            continue
        checked(state in {"completed","error"})
        states[state] += 1
        stamp, duration = record_body.get("start"), record_body.get("elapsed_s")
        end = None
        if stamp is not None and duration is not None:
            checked(all(type(x) in (float, int) and math.isfinite(x) and x >= 0 for x in (stamp, duration)))
            end = int(stamp + duration)
            checked(0 < end <= now + 5)
            record(hourly, now, end)
        recent.append(dict(entry, at=end, result="done" if state == "completed" else "failed"))
        verdict = result_class(directory, key, spec, record_body)
        states[verdict] += 1
        calls = record_body.get("requests")
        if not isinstance(calls, list):
            total_known = False
            continue
        for call in calls:
            rid = call["id_sha256"]
            checked(re.fullmatch(r"[a-f0-9]{64}", rid) and rid not in requests)
            requests.add(rid)
            tokens = (call.get("tokens") or {}).get("total")
            in_window = end is not None and now // 3600 - end // 3600 < 24
            if in_window:
                window_calls += 1
            if tokens is None:
                partial += 1
                continue
            checked(integer(tokens))
            all_tokens += tokens
            if in_window:
                record(usage, now, end, tokens)
                metered += 1
    recent.sort(key=lambda x: x["at"] or 0, reverse=True)
    remaining = len(plan) - len(seen)
    state = ("running" if active else "attention" if states["unresolved"] else
             "queued" if waiting else "idle" if remaining else "complete")
    out = dict(total=len(plan), completed=len(recent), active=len(active), backlog=len(waiting),
               state=state, schools=len(schools), firstYear=years[0], lastYear=years[-1],
               failed=states["error"], succeeded=states["completed"], unresolved=states["unresolved"],
               unstarted=remaining, candidates=states["candidate"], review=states["review"],
               unreviewed=states["unreviewed"], recent=recent[:3], current=active[:3], queued=waiting[:3],
               eligibility=eligible, hours=hourly, progressAt=recent[0]["at"] if recent else None)
    if active:
        out["activeUntil"] = min(r["until"] for r in active)
    if total_known:
        out.update(allCalls=len(requests), allMeteredCalls=len(requests) - partial,
                   calls=window_calls, meteredCalls=metered)
        if not partial:
            out["allTokens"] = all_tokens
        if window_calls == metered and not states["unresolved"]:
            out.update(tokens=sum(usage), tokenHours=usage)
    if states["unresolved"] or any(r["at"] is None for r in recent):
        # Never turn incomplete usage, timing or dispatch evidence into a zero.
        for k in ("calls","meteredCalls","tokens","tokenHours","hours","allTokens","allCalls","allMeteredCalls"):
            out.pop(k, None)
    return out


def ranking_snapshot(now, directory):
    """Only a sealed, explicitly promoted first-20 result is eligible."""
    path=directory/"operations.json"
    checked(path.resolve(strict=True)==path and path.is_file() and path.stat().st_size<=32_768)
    record=strict(path.read_bytes())
    body=record["summary"]
    checked(set(record)=={"summary","digest"} and record["digest"]==fingerprint(body))
    checked(set(body)=={"schema","order","selection","result","counts","hours"})
    checked(body["schema"]=="research.ranking.operations/2" and
            body["order"]=="f8129d6745b4efa7dad40e664d1ec37679a775d8cf3a39fa10cfb3d55290f99b" and
            body["selection"]=="4689b8a6be6fd644969994df47c6e53353bdba3c8ad4cfcf5d500521f8b6c0c2" and
            re.fullmatch(r"[a-f0-9]{64}",body["result"]))
    counts=body["counts"]
    keys=frozenset("""schools metrics total completed submitted noData failed waiting blocked pending active unresolved completeSchools partialSchools unresolvedSchools pendingSchools schoolNotFound metricNotFound periodNotFound scopeNotFound candidates held leads approved revoked inReview events recovered searchIssues readIssues parseIssues runtimeIssues gatewayIssues requests verified tokens modelSchools directInputs webSteps progressAt baselineRetained baselineMissing scoreRows scoreChanges rankChanges""".split())
    checked(isinstance(counts,dict) and set(counts)==keys and all(integer(x) for x in counts.values()))
    checked(counts["schools"]==20 and counts["metrics"]==20 and counts["total"]==400)
    hours=body["hours"]
    checked(type(hours) is list and 0<len(hours)<=512)
    series=[bins(),bins(),bins()]
    previous=-1
    for point in hours:
        checked(type(point) is list and len(point)==4 and all(integer(x) for x in point))
        hour=point[0]
        checked(previous<hour<=counts["progressAt"]//3600 and hour<=now//3600)
        previous=hour
        for i,values in enumerate(series):
            index=23-(now//3600-hour)
            if 0<=index<24:values[index]+=point[i+1]
    for i,name in enumerate(("completed","requests","tokens"),1):
        checked(sum(point[i] for point in hours)==counts[name])
    return dict(counts, hours=series[0], requestHours=series[1], tokenHours=series[2])


def budget_research(now, readonly, root):
    from backend.ranking.rosters import monitor as roster_scope
    directory = Path(os.environ.get("RESEARCH_BUDGET_DIR", root/"research/budget"))
    bundle = roster_scope.live(root)
    plan, names = pilot(directory)
    with readonly(directory / "research.db") as db:
        checked(db.execute("pragma query_only").fetchone() == (1,))
        rows = db.execute("select id,spec,expires,result from tasks order by rowid")
        result = budget(now, directory, plan, rows, bundle[2]["count"])
    # Seven pilot schools do not have an entry in the published thousand.
    # Use only signed-off roster labels, never text from research results.
    titles = strict(roster_scope.verified(bundle, "labels.json"))
    result["researchNames"] = {q:[names[q], titles.get(q)] for group in ("recent","current","queued")
                               for row in result[group] for q in [row["school"]]}
    return result


def research(now, readonly, root):
    import sqlite3
    errors=(OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError,IndexError,AttributeError)
    try:
        result=budget_research(now, readonly, root)
    except (*errors,sqlite3.Error,ImportError):
        result={"state":"missing","at":now}
    try:
        directory=Path(os.environ.get("RESEARCH_OPERATIONS_DIR", root/"research/ranking"))
        result["rankingResearch"]=ranking_snapshot(now,directory)
    except errors:
        result["rankingResearch"]={"state":"missing"}
    return result


def refresh(now, readonly, root, service):
    from backend.ranking.rosters import monitor as roster_scope
    directory = Path(os.environ.get("STATUS_REFRESH_DIR", root/"wiki/refresh"))
    bundle = roster_scope.live(root)
    period = bundle[2]
    published = roster_scope.union(root)
    selected = strict(roster_scope.verified(bundle, period["refreshFile"]))
    ids = set(selected)
    checked(ids <= published and len(ids) == len(selected) == period["refreshCount"] and
            roster_scope.membership(ids) == period["refreshDigest"])
    baseline = {strict(line)["qid"] for line in (directory / "baseline/tag-records.jsonl").read_bytes().splitlines()
                if line}
    current, queued, finished, counts, hours = [], [], [], Counter(), bins()
    with readonly(directory / "live/state/queue/queue.db") as db:
        checked(db.execute("pragma query_only").fetchone() == (1,))
        seen = set()
        for q, state, changed, expires in db.execute(
                "select qid,status,updated_at,lease_expires_at from messages order by updated_at,qid"):
            if q not in ids:
                continue
            checked(q not in seen)
            seen.add(q)
            if state in ("done","dead","failed"):
                end = int(changed)
                checked(0 < end <= now + 5)
                record(hours, now, end)
                finished.append(dict(school=q, at=end, result="done" if state == "done" else "failed"))
            elif state == "leased" and expires and expires > now and service == "active":
                current.append(dict(school=q, result="running", until=int(expires)))
            else:
                checked(state in ("pending","leased"))
                queued.append(dict(school=q, result="queued"))
            counts[state] += 1
    reused = len((baseline & ids) - seen)
    unstarted = len(ids - seen - baseline)
    scanned = strict((directory / "live/scan.json").read_bytes())
    scan_at = int(datetime.fromisoformat(scanned["checked_at"].replace("Z", "+00:00")).timestamp())
    checked(0 < scan_at <= now + 5)
    failed = counts["dead"] + counts["failed"]
    state = ("stopped" if service != "active" else "running" if current else
             "queued" if queued else "attention" if failed or unstarted or now-scan_at>86400 else "idle")
    return dict(state=state, total=len(ids), completed=len(finished)+reused, active=len(current),
                backlog=len(queued), recent=finished[::-1][:3], current=current[:3], queued=queued[:3],
                activeUntil=min((r["until"] for r in current), default=None),
                failed=failed, dead=counts["dead"], succeeded=counts["done"], reused=reused,
                hours=hours, approved=len(published), unstarted=unstarted, lastScanAt=scan_at)


def cohorts(root):
    from backend.ranking.rosters import monitor as roster_scope
    base, doc, period = roster_scope.live(root)
    return dict(state="complete", universe=doc["university_universe"]["count"], seeds=period["count"],
                excluded=period["excluded"], held=period["held"], withSite=period["site"],
                published=len(roster_scope.union(root)), refresh=period["refreshCount"])
