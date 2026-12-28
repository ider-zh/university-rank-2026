"""Resolve every (seed, metric, reporting period, scope) independently."""
from collections import Counter
import re
from .contract import (SCALES,WORD_RAW,ABSENCE,OUTCOMES,DRAFT,Invalid,draft,expect,observation,
                       policy_key,run_record,task_record,validate_observation)
from .evidence import DEFS,METRICS,RULES,TARGET
from .inference import checked_meter,SKILL
from .financial import fallback
from .selection import validate
from .sources import LOOKUPS,validate_sources
from ..store import digest

TERMINAL={"submitted","no_data"}
RUNTIME_STATES={"pending","running","blocked","retry","failed","execution_unknown"}
STEP_STAGES={"search","fetch","download","parse","extract","harness","skill",
           "model","gateway","validate","persist","project"}
CAUSE_RANK={"execution_unknown":0,"blocked":1,"failed":2,"retry":3,"running":4,"pending":5}


def issue(qid,stage,code,*,step,attempt,start,end,link=None,recovered=None,
          status=None,metrics=(),resolution="failed",extra=None):
    expect(stage in STEP_STAGES,"stage")
    key="err."+digest([qid,stage,code,step,attempt,link])
    return dict(id=key,qid=qid,stage=stage,code=code,attempt=attempt,stepId=step,started=start,
        ended=end,status=status,evidenceDigest=link,metrics=sorted(metrics),
        disposition="recovered" if recovered else resolution,recovery=recovered,diagnostics=extra or {})


def group(metric):
    return "finance" if metric.startswith("finance.") else "people"


def applies(step,m):
    return step["group"] in ("both",group(m))


def web_issues(record):
    out=[]
    for p in record["steps"]:
        if not p.get("code"):continue
        details={k:p[k] for k in ("source","action","recordId","inputDigest","engine","language",
            "attempts","error","frames","elapsedMs","status","bytes","reference","recoveredAt")}
        out.append(issue(record["row"]["qid"],p["stage"],p["code"],step=p["stepId"],
                  attempt=p["attempt"],start=p["started"],end=p["ended"],status=p["status"],
                  link=p["responseDigest"],recovered=p["recovery"],resolution=p["resolution"],
                  metrics=[m for m in DEFS if applies(p,m)],extra=details))
    return out


def evidence_index(record):
    packet=record["evidence"]["packet"]
    index={d["id"]:d for d in record["evidence"]["documents"]}
    return {clip["id"]:index[clip["document"]] for clip in packet["blocks"]}


def session_state(record):
    rec=record["session"]
    if not rec:
        return "pending","pending.not-started"
    ex=rec["execution"]
    if ex["state"]=="execution_unknown" or ex.get("requests") and not record.get("meter"):
        return "execution_unknown","gateway.unreconciled"
    if ex["state"]=="error":
        return "failed",ex["reason"]
    if ex["state"]=="skipped":
        expect(not record["evidence"]["canRead"] and not ex.get("requests"),"invalid-skip")
        return "ok","no-eligible-passage"
    expect(ex["state"]=="completed" and ex.get("requests") and ex["skill"] and
           ex["trace"]["loaded_before_read"] and len(ex["calls"])==1 and
           ex["calls"][0]["task"]==digest(record["evidence"]["packet"]),"invalid-session")
    expect(checked_meter(ex,[f"{key}|2|{m['input']}|{m['output']}|{m['quota']}|{m['seconds']}|{m.get('stream','ok')}"
            for key,m in record["meter"].items()])==record["meter"],"meter mismatch")
    return "ok","model-read"


def validate_record(record,batch,mapping):
    row=record["row"]
    q=row["qid"]
    ev=record["evidence"]
    expect(row==batch["schools"][row["position"]-1] and mapping["qid"]==q==ev["packet"]["qid"]
           and ev["selection"]==batch["selectionSha256"] and ev["sourcePlan"]==digest(LOOKUPS)
           and ev["metrics"]==digest(METRICS) and ev["rules"]==RULES and ev["packet"]["target"]==TARGET
           and ev["packet"]["scope"]==mapping["scope"],"record-binding")
    if record["session"]:
        req=record["session"]
        expect(req["spec"]["qid"]==q and req["spec"]["evidence"]==digest(ev)
               and req["spec"]["selection"]==ev["selection"] and req["spec"]["skill"]==SKILL and
               req["key"]==digest(req["spec"]),"session-binding")
        if req["execution"].get("result"):
            expect(req["execution"]["result"]["qid"]==q,"cross-school result")
    labels=[x["label"] for x in record["steps"]]
    expect(len(labels)==len(set(labels)) and len({x["stepId"] for x in record["steps"]})==len(labels),
           "duplicate-source")
    must={"search-people","search-finance",*["source-"+str(k+1) for k in range(len(mapping["sources"]))]}
    if row["websites"]:must.add("home")
    expect(must<=set(labels),"required-source-absent")
    expect(set(record["identified"])<={d["id"] for d in ev["documents"]},"identity-doc")


def proof(record,metric):
    row=record["row"]
    routes=[s for s in record["steps"] if applies(s,metric)]
    searches=[s for s in routes if s["action"]=="search"]
    all_search=[s for s in record["steps"] if s["action"]=="search"]
    recognised=bool(record["identified"])
    # A missing website is not proof. A single miss or a timeout never closes a school.
    # A positive institution document plus a targeted search can close a metric.
    missing_institution=(not recognised and not row["websites"] and not record["evidence"]["documents"]
             and len({s["inputDigest"] for s in all_search})>=2
             and all(s["resolution"] in {"ok","no-results"} and s.get("matched")==0 for s in all_search)
             and any(s["resolution"]=="no-results" for s in all_search))
    required=list(routes if recognised else record["steps"])
    evidence=all(s["resolution"] in {"ok","no-results"} and s["responseDigest"] and s["status"]==200 and
                 (s["action"]!="search" or
                  (s["resolution"]=="no-results" and s["resultCount"]==0 or
                   s["resolution"]=="ok" and s["resultCount"]>0)) for s in required)
    complete=bool(evidence and searches and (recognised or missing_institution))
    return dict(complete=complete,schoolFound=recognised,schoolSearched=missing_institution,
               required=[s["stepId"] for s in required],searches=len(searches),
               noResults=sum(s["resolution"]=="no-results" for s in searches),
               documents=len(record["evidence"]["documents"]),subjectDocuments=record["identified"])


def validate_proposals(record,patches=None):
    """Validate each model suggestion against the exact source. Never trust model absence."""
    q=record["row"]["qid"]
    session=record["session"]
    if not session or session["execution"]["state"]!="completed":
        return [],[]
    ex=session["execution"]
    packet=record["evidence"]["packet"]
    docs=evidence_index(record)
    out={}
    issues=[]
    rows=ex["result"]["rows"]
    # Offline evidence corrections remain distinct from the original model answer.
    for i,raw in enumerate(rows):
        m=raw.get("metric") if isinstance(raw,dict) else None
        targets=[m] if type(m) is str and m in DEFS else list(DEFS)
        key=digest([q,ex["answer_sha256"],i,raw])
        entry=(patches or {}).get(key)
        candidate=raw
        problem=None
        try:
            expect(type(raw) is dict and type(raw.get("block")) is str and raw["block"] in docs,"block")
            expect(docs[raw["block"]]["id"] in record["identified"],"source-identity")
            obj=validate_observation(observation(raw,docs[raw["block"]],packet))
        except Invalid as exc:
            problem=exc.code
            obj=None
        if problem in {"scale","unanchored-number"} and not entry and type(raw) is dict and type(raw.get("block")) is str and raw.get("block") in docs:
            # Lossless primitive repair, or an independently recomputed written count.
            corrected=dict(raw)
            repair=None
            if problem=="scale" and type(raw.get("scale")) is str and raw["scale"] in {str(i) for i in SCALES}:
                corrected["scale"]=int(raw["scale"])
                repair="string-scale-to-integer"
            elif problem=="unanchored-number" and m=="students.headcount" and raw.get("scale")==1:
                words=list(WORD_RAW.finditer(raw["quote"]))
                if len(words)==1 and not re.search(r"\d",raw["quote"]):
                    corrected["raw"]=words[0][1]
                    repair="independent-word-count"
            if repair:
                try:
                    obj=validate_observation(observation(corrected,docs[raw["block"]],packet))
                    entry=dict(qid=q,metric=m,original=digest(raw),proposal=corrected,reason=repair)
                except Invalid:
                    obj=None
        if entry:
            expect(entry["qid"]==q and entry["metric"]==m and entry["original"]==digest(raw),"correction key")
            problem=problem or "context"
            candidate=entry.get("proposal")
            obj=None
            if candidate is not None:
                expect(candidate.get("metric")==m and candidate["block"] in docs and
                       docs[candidate["block"]]["id"] in record["identified"],"correction-scope")
                obj=validate_observation(observation(candidate,docs[candidate["block"]],packet))
        if problem:
            issues.append(issue(q,"validate","validate."+problem,step=key,attempt=1,
                          start=session["started"],end=session["ended"],link=digest(raw),metrics=targets,
                          recovered=entry["reason"] if entry else None,
                          extra=dict(answer=ex["answer_sha256"],row=i)))
        if obj:out[obj["id"]]=obj
    return list(out.values()),issues


def field_status(coverage,execution,observations,errors):
    """Accept complete individual fields even if other groups fail."""
    state,reason=execution
    if state in {"pending","running","execution_unknown"}:
        return state,reason,[]
    usable=[o for o in observations if not set(o["flags"]).intersection({
        "projection","wrong-population","faculty-subset","fte-headcount","instruction-included",
        "stock-not-shown","budget-mix","outside-period","period-missing","label-outside-quote",
        "currency-unverified","scale-uncertain"})]
    if usable:
        # Keep every observation at the same reporting date. Never majority-vote a conflict.
        year=max(o["period"]["endYear"] for o in usable)
        latest=[o for o in usable if o["period"]["endYear"]==year]
        values={digest([o["value"],o["unit"],o["currency"],o["period"],o["quality"]]) for o in latest}
        if len(values)>1:why="review_conflict"
        elif all(o["value"] is None for o in latest):why="disclosed_missing"
        elif any(o["flags"] for o in latest):why="review_scope_or_precision"
        else:why="candidate"
        return "submitted",why,latest
    if state=="failed":return state,reason,[]
    failures=[v for v in errors if v["disposition"] in RUNTIME_STATES]
    if failures:
        fault=min(failures,key=lambda x:CAUSE_RANK[x["disposition"]])
        return fault["disposition"],fault["code"],[]
    if not coverage["complete"]:return "blocked","identity_or_coverage_unresolved",[]
    if coverage["schoolSearched"]:return "no_data","school_not_found",[]
    if any("period-missing" in o["flags"] or "outside-period" in o["flags"] for o in observations):
        return "no_data","period_not_found",[]
    if observations:
        if all(set(o["flags"]).intersection({"projection","faculty-subset","fte-headcount",
             "wrong-population","instruction-included","budget-mix"}) for o in observations):
            return "no_data","scope_not_found",[]
        return "blocked","source_needs_review",[]
    return "no_data","metric_not_found",[]


def one_school(batch,record,patches=None):
    row=record["row"]
    q=row["qid"]
    mapping=LOOKUPS["entities"][row["position"]-1]
    validate_record(record,batch,mapping)
    state=session_state(record)
    observations,problems=validate_proposals(record,patches)
    errors=web_issues(record)+problems
    session=record["session"]
    deterministic=[]
    if state[0]=="failed":
        try:
            deterministic=fallback(record)
        except Invalid as exc:
            errors.append(issue(q,"validate","validate."+exc.code,step=session["key"],attempt=1,
                          start=session["started"],end=session["ended"],link=session["spec"]["evidence"],
                          metrics=[m for m in DEFS if group(m)=="finance"]))
    observations.extend(deterministic)
    if state[0] not in {"ok","pending"} and session:
        ex=session["execution"]
        code=state[1]
        stage=code.split(".")[0]
        errors.append(issue(q,stage if stage in STEP_STAGES else "harness",code,
              step=session["key"],attempt=1,start=session["started"],end=session["ended"],
              link=session["spec"]["evidence"],metrics=list(DEFS),resolution=state[0],
              extra={k:ex.get(k) for k in ("error","frames","lastEvent","requestsStarted","requestIds","streamError")}))
    if session and session["execution"].get("trace",{}).get("errors"):
        ex=session["execution"]
        if ex.get("skill"):
            errors.append(issue(q,"skill","skill.first-load",step=session["key"],attempt=1,
                          start=session["started"],end=session["ended"],link=ex.get("answer_sha256"),
                          metrics=list(DEFS),recovered="same-session-before-read"))
    revision=digest([record["evidence"]["sourcePlan"],record["evidence"]["sources"],
                     record["evidence"]["metrics"],record["evidence"]["rules"]])
    results=[]
    compat=[]
    tasks=[]
    for metric in DEFS:
        proof_doc=proof(record,metric)
        related=[v for v in errors if metric in v["metrics"]]
        hints=[o for o in observations if o["metric"]==metric]
        status,why,chosen=field_status(proof_doc,state,hints,related)
        task=policy_key(batch["selectionSha256"],q,metric,mapping["scope"],revision)
        steps=[p for p in record["steps"] if p["stepId"] in proof_doc["required"]]
        spec=task_record(task,q,metric,revision,steps,min(p["started"] for p in steps))
        tasks.append(spec)
        ex=session["execution"] if session else {}
        ends=[p.get("recoveredAt") or p["ended"] for p in steps]
        if session:ends.append(session["ended"])
        data=dict(taskId=task,position=row["position"],qid=q,metric=metric,definition=DEFS[metric]["version"],
                  scope=mapping["scope"],period=TARGET,state=status,reason=why,attempt=1,
                  observations=sorted({o["id"] for o in chosen}),session=session["key"] if session else task,
                  leads=sorted(o["id"] for o in hints if o not in chosen),errors=[v["id"] for v in related],
                  coverage=proof_doc,model=ex.get("model") or (session["spec"]["model"] if ex.get("requests") else "none"),
                  runtime="opencode" if ex.get("requests") or ex.get("requestsStarted") else "web-reader",
                  ended=max(ends),rankingAction="preserve_existing",adopted=False)
        run=run_record(spec,data)
        if run:compat.append(run)
        for o in chosen:compat.extend(draft(o,task,data["ended"]))
        data["route"]="verified-table" if chosen and all(o in deterministic for o in chosen) else data["runtime"]
        results.append(data)
    return dict(qid=q,position=row["position"],tasks=tasks,results=results,observations=observations,
                errors=errors,compat=compat,independentTable=[o["id"] for o in deterministic])


def outcome_group(items):
    good=sum(x["state"] in TERMINAL for x in items)
    if good==len(items):return "complete"
    if good:return "partial"
    return "pending" if all(x["state"] in {"pending","running"} for x in items) else "unresolved"


def summarize(rows,source):
    all_fields=[t for row in rows for t in row["results"]]
    counts=Counter(t["state"] for t in all_fields)
    expect(sum(counts.values())==len(rows)*len(DEFS)==len({f["taskId"] for f in all_fields}),"coverage")
    expect(set(counts)<=set(OUTCOMES),"status")
    nulls=Counter(t["reason"] for t in all_fields if t["state"]=="no_data")
    expect(set(nulls)<=set(ABSENCE) and all(t["coverage"]["complete"] and not t["observations"]
           for t in all_fields if t["state"]=="no_data"),"no-data-proof")
    coverage=Counter(outcome_group(row["results"]) for row in rows)
    misses={k:nulls[k] for k in ABSENCE}
    events=[e for row in rows for e in row["errors"]]
    expect(len({e["id"] for e in events})==len(events),"issue-collision")
    charges={}
    requests=[]
    for row in source:
        if row["session"]:
            requests+=row["session"]["execution"].get("requests",[])
        bill=row.get("meter") or {}
        expect(not charges.keys() & bill.keys(),"duplicate-charge")
        charges.update(bill)
    expect(len(requests)==len({r["id_sha256"] for r in requests}),"duplicate-inference")
    quality=Counter(t["reason"] for t in all_fields if t["state"]=="submitted")
    return dict(schools=len(rows),schoolStatus={s:coverage[s] for s in ("complete","partial","unresolved","pending")},
          metrics=len(DEFS),total=len(all_fields),effective=counts["submitted"]+counts["no_data"],
          outcomes={k:counts[k] for k in OUTCOMES},absence=misses,submission=dict(quality),
          observations=sum(len(r["observations"]) for r in rows),
          held=sum(len(t["observations"]) for t in all_fields),leads=sum(len(t["leads"]) for t in all_fields),
          approved=0,revoked=0,events=len(events),recovered=sum(bool(e.get("recovery")) for e in events),
          unresolvedByStage=dict(Counter(e["stage"] for e in events if not e.get("recovery"))),
          faults=dict(Counter(e["code"] for e in events)),
          directFields=sum(DEFS[t["metric"]]["rankingInput"] and t["state"]=="submitted" for t in all_fields),
          webSteps=sum(len(r["steps"]) for r in source),
          attempts=sum(len(s["attempts"]) for r in source for s in r["steps"]),
          billableSessions=sum(bool(r["session"] and r["session"]["execution"].get("requests")) for r in source),
          requests=len(requests),verified=len(charges),quota=sum(v["quota"] for v in charges.values()),
          tokens=sum(v["input"]+v["output"] for v in charges.values()),money=None)


def settle_batch(source,patches=None):
    batch=validate(source["selection"])
    validate_sources(batch,LOOKUPS)
    expect(source["version"]=="research.ranking.receipts/2" and source["rules"]==RULES and
        source["dictionary"]==digest(METRICS) and source["source"]==digest(LOOKUPS) and
        [r["row"] for r in source["records"]]==batch["schools"],"batch binding")
    rows=[one_school(batch,r,patches) for r in source["records"]]
    if patches:
        repaired={item["stepId"] for row in rows for item in row["errors"] if item["stage"]=="validate"
                  and item.get("recovery")}
        expect(set(patches)<=repaired,"unused correction")
    return dict(schema="research.ranking.result/2",selection=batch["selectionSha256"],order=batch["orderSha256"],
                inputDigest=digest(source),patchDigest=digest(patches or {}),summary=summarize(rows,source["records"]),
                schools=rows)
