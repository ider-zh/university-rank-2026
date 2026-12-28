"""Pure input overlay. Only a separately approved fact can change a score input.

The caller owns the scoring version, date, identity graph and precedence of
existing facts. Research outcomes never create a numeric default or a penalty.
"""
from copy import deepcopy
import math
from .contract import DEFS,expect,OUTCOMES,validate_observation
from ..store import digest

INPUTS={"students.headcount":"student_count","faculty.headcount":"faculty_count",
        "finance.endowment_balance":"endowment_usd"}
ALLOWED_BASE=("wikidata","wikipedia","other")


def reviewed_fact(observation,review,fact,identity_version):
    """Join the exact reviewed object and immutable fact, not a bare accept flag."""
    o=validate_observation(observation)
    expect(review["candidate_id"]==o["id"]==fact["observation_id"] and fact["review_id"]==review["id"]
           and bool(fact["id"]) and bool(review["id"]) and review["verdict"]=="accept"
           and review.get("reviewer") and review["reviewer"]!="policy.research-v2"
           and review.get("policy_version") and not fact.get("revoked"),"not-approved")
    expect(o["quality"]=="exact" and o["value"] is not None and o["period"] and not o["flags"],"unsafe-result")
    return dict(id=fact["id"],source="research",review_id=review["id"],accepted=True,
                qid=o["qid"],identity_version=identity_version,metric=o["metric"],scope=o["scope"],
                definition=o["definition"],period=o["period"],unit=o["unit"],currency=o["currency"],
                value=o["value"],supersedes=fact.get("supersedes"),observation_id=o["id"])


def mismatch(spec,fact):
    if not fact.get("id") or fact.get("accepted") is not True or not fact.get("review_id") or fact.get("revoked"):
        return "not_approved"
    for key in ("qid","identity_version","metric","definition","unit","scope","period","currency"):
        if key not in fact or spec[key]!=fact[key]:return "different_"+key
    v=fact.get("value")
    if (type(v) not in (int,float) or not math.isfinite(v) or v<0 or
            spec["unit"]=="person" and type(v) is not int):
        return "invalid_value"
    if fact.get("source") not in (*ALLOWED_BASE,"research"):return "unknown_source"
    return None


def select_fact(spec,result,existing=(),reviewed=()):
    """Existing facts in the ranking's locked order are the fallback, one field at a time."""
    metric=spec["metric"]
    expect(metric in INPUTS and spec["unit"]==DEFS[metric]["unit"] and spec["scope"]=="institution" and
           spec["definition"]==DEFS[metric]["version"] and spec["period"] and
           spec["period"].get("precision") in {"day","year","year_span","academic","fiscal","range"} and
           spec["currency"]==("USD" if DEFS[metric]["unit"]=="money" else None) and
           bool(spec["identity_version"]) and bool(spec["scoring_version"]),"unlocked-input")
    expect(result["metric"]==metric and result["qid"]==spec["qid"] and result["state"] in OUTCOMES,
           "wrong-outcome")
    audit=[]
    good=[]
    new=[]
    for f in existing:
        note=mismatch(spec,f)
        if note or f.get("source") not in ALLOWED_BASE:
            audit.append([f.get("id"),note or "not_base"])
        else:
            good.append(f)
    baseline=good[0] if good else None
    current=baseline
    for f in reviewed:
        note=mismatch(spec,f)
        if not note and (result["state"]!="submitted" or f.get("source")!="research"
                         or not f.get("observation_id") or f["observation_id"] not in result["observations"]):
            note="unrelated_observation"
        if note:
            audit.append([f.get("id"),note])
        else:
            new.append(f)
    if len({f["value"] for f in new})>1:
        audit.extend([f["id"],"conflict"] for f in new)
    elif new:
        fresh=new[0]
        if not baseline or fresh.get("supersedes")==baseline["id"]:
            current=fresh
        else:
            audit.append([fresh["id"],"no_explicit_supersession"])
    if current is not None:
        pick={k:current[k] for k in ("id","source","value")}
        reason="use_existing" if current is baseline else "approved_research"
    else:
        pick=None
        reason="no_approved_fact"
    return dict(qid=spec["qid"],metric=metric,scoringVersion=spec["scoring_version"],
                picked=pick,reason=reason,researchState=result["state"],excluded=audit,
                requiresRecompute=current is not baseline and (not baseline or current["value"]!=baseline["value"]))


def existing_input(record):
    """Only emit independently accepted facts in a production adapter.

    Here the seed bundle has no statement qualifiers and the work queue has
    candidate observations, not accepted facts. Preserve their provenance.
    """
    hints=[]
    for v in record["wikidata"]:
        m={"P2196":"students.headcount","P1128":"staff.headcount"}.get(v["property"])
        if m:
            hints.append(dict(source="wikidata",id=v["ref"],metric=m,reason="claim_period_and_scope_unverified"))
    for v in record["wikipedia"]:
        o=v["observation"]
        hints.append(dict(source="wikipedia",id=o["id"],metric=o["metric"],
                          reason="hold" if any(r["verdict"]=="hold" for r in v["review"]) else "no_fact_record"))
    return hints


def decide_inputs(locks,outcomes,approved_base,approvals):
    """Join outcomes to signed inputs; never read a candidate as a numeric fact."""
    records={(x["qid"],x["metric"]):x for x in outcomes}
    expect(len(records)==len(outcomes),"duplicate task")
    decisions={}
    for spec in locks:
        key=spec["qid"],spec["metric"]
        expect(key in records and key not in decisions,"missing or duplicate score target")
        facts=[reviewed_fact(o,r,f,spec["identity_version"]) for o,r,f in approvals.get(key,())]
        decisions[key]=select_fact(spec,records[key],approved_base.get(key,()),facts)
    return decisions


def retained_snapshot(archive,cohort,results,decisions):
    """Preserve the locked archive exactly. A real input change invalidates the scoring cohort."""
    values=deepcopy(archive["inputs"])
    scores=deepcopy(archive["scores"])
    before=digest([values,scores])
    allow=set(cohort)
    expect(set(values)<=allow and set(scores)<=allow,"foreign school")
    changed=[]
    for item in results:
        q,m=item["qid"],item["metric"]
        expect(q in allow and m in DEFS,"unknown task")
        if m not in INPUTS:continue
        why=decisions.get((q,m))
        if why is None or not why["requiresRecompute"]:continue
        expect(why["qid"]==q and why["metric"]==m and item["state"]=="submitted"
               and why["picked"] and why["picked"]["source"]=="research","invalid update")
        values.setdefault(q,{})[INPUTS[m]]=why["picked"]["value"]
        changed.append([q,m])
    if changed:
        return dict(archiveDigest=before,changed=changed,recompute="entire_normalisation_population",
                    inputs=values,scores=None)
    return dict(archiveDigest=before,changed=[],recompute=None,inputs=values,scores=scores)


def compare_baseline(baseline,plan,results):
    """Non-scoring replay against the exact same QIDs, including the genuinely missing schools."""
    qs=[r["qid"] for r in plan["schools"]]
    expect(plan["selectionSha256"]==baseline["selection"] and set(qs)==set(baseline["schools"]),
           "baseline mismatch")
    keys={(r["qid"],r["metric"]) for r in results}
    expect(len(results)==len(keys)==len(DEFS)*len(qs) and keys=={(q,m) for q in qs for m in DEFS},
           "incomplete outcomes")
    archive=baseline["archive"]
    history=retained_snapshot(archive,qs,[],{})
    # No lifetime, scope or timing assumed for an unqualified observation.
    # This snapshot contains zero independently approved new values.
    # These are scoring targets for the 2025 archive replay. They confer no date
    # on the original values; those remain opaque inputs to a frozen score.
    locks=[dict(qid=q,metric=m,identity_version=plan["membership"],definition=DEFS[m]["version"],
           unit=DEFS[m]["unit"],currency="USD" if DEFS[m]["unit"]=="money" else None,
           scope="institution",period={"precision":"year","year":2025},
           scoring_version="university_final_scores_20251201") for q in qs for m in INPUTS]
    decisions=decide_inputs(locks,results,{}, {})
    prior=retained_snapshot(archive,qs,results,decisions)
    absences=retained_snapshot(archive,qs,[r for r in results if r["state"]=="no_data"],decisions)
    expect(prior==history==absences,"snapshot changed")
    report=[]
    for q in qs:
        hints=existing_input(baseline["schools"][q])
        for m,k in INPUTS.items():
            v=archive["inputs"].get(q,{}).get(k)
            item=next(t for t in results if t["qid"]==q and t["metric"]==m)
            report.append(dict(qid=q,metric=m,state=item["state"],reason=item["reason"],
                          scoringVersion="university_final_scores_20251201",approvedResearch=False,
                          decision="retain_archived_input" if v is not None else "preserve_missing",
                          source="historical_wikipedia_extract" if v is not None else None,
                          baselineState=baseline["schools"][q]["state"],
                          hints=[x for x in hints if x["metric"]==m],scoreAvailable=q in archive["scores"]))
    return dict(qids=len(qs),archivedScores=len(archive["scores"]),archivedInputRows=len(archive["inputs"]),
                scoreChanges=sum(prior["scores"][q]!=v for q,v in archive["scores"].items()),
                rankChanges=sum(prior["scores"][q]["rank"]!=v["rank"] for q,v in archive["scores"].items()),
                eligibilityChanges=len(set(prior["scores"])^set(history["scores"])),
                originalDigest=history["archiveDigest"],afterDigest=digest([prior["inputs"],prior["scores"]]),
                baselineSources=archive["hashes"],decisions=report,recalculated=False)
