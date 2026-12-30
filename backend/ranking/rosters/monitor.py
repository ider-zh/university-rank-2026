"""Read-only selectors for monitoring the active cohorts on 227."""
import json
import os
from pathlib import Path
import re
from collections import Counter

from .bind import check_pool_views
from .roster_client import read_bundle, read_seed_bundle, verified, decode, require, membership


def live(root):
    return read_bundle(Path(os.environ.get("UNIRANK_ROSTER_ROOT") or root / "rosters"))


def union(root):
    bundle = live(root)
    rows = decode(verified(bundle,"ranked_university_union.json"))["universities"]
    members = {r["qid"] for r in rows}
    expected = bundle[1]["ranked_university_union"]
    require(len(rows) == len(members) == expected["count"] and
            membership(members) == expected["qidDigest"], "publication membership")
    return members


def rank_scope(connection, bundle):
    """One row per active seed. Billing must still account for every actual call."""
    period = bundle[2]
    rows = list(connection.execute("""SELECT j.qid,j.state,j.site,j.pool,j.origin,j.at,j.seq,j.name,j.next
                                   FROM jobs j WHERE j.qid IN (SELECT qid FROM university_seeds)"""))
    require(len(rows) == period["count"] and membership(i[0] for i in rows) == period["qidDigest"],
            "ranking membership")
    pools = Counter(i[3] for i in rows)
    counts = Counter(i[1] for i in rows)
    require(set(counts) <= {"queued","running","failed","held","empty","no_page","structure","value"}
            and pools == period["pools"] and sum(i[2] for i in rows) == period["site"], "seed dimensions")
    return rows, counts


def ranking(now, readonly, root, unit, task, history):
    b = read_seed_bundle() if "UNIRANK_SEED_BUNDLE" in os.environ else live(root)
    cutoff = (now//3600-23)*3600
    with readonly(Path(os.environ["STATUS_RANKING_QUEUE"])) as db:
        if b[1].get("scope") == "university_seeds":
            check_pool_views(db, b)
        else:
            require(db.execute("select value from control where key='input'").fetchone() ==
                    (b[1]["pins"]["input"],), "foreign ranking input")
        rows, counts = rank_scope(db,b)
        mode = db.execute("select value from control where key='mode'").fetchone()
        calls = metered = 0
        bins = [0]*24
        for t,x,y in db.execute("""select coalesce(ended,started),input,output from calls
                                   where coalesce(ended,started)>=?""",(cutoff,)):
            ix = (t-cutoff)//3600
            if 0 <= ix < 24:
                calls += 1
                if x is not None and y is not None:
                    metered += 1
                    bins[ix] += x+y
        allcalls,known,spent = db.execute(
            "select count(*),count(input),coalesce(sum(input+output),0) from calls").fetchone()
    done, current, queued = [], [], []
    reused = new = med_done = missing = 0
    for row in rows:
        q,state,site,pool,origin,t,seq,name,due = row
        missing += not site
        reused += origin == "reuse"
        if state == "running":
            current.append(row)
        elif state == "queued":
            queued.append(row)
        else:
            med_done += pool == "medical"
            if origin == "full":
                done.append(row)
                new += state in ("value","empty")
    done.sort(key=lambda r:(r[5] or 0,r[6]),reverse=True)
    queued.sort(key=lambda r:(r[8] or 0,r[6]))
    if unit != "active":
        queued = current+queued
        current = []
    state = ("complete" if not current and not queued else "stopped" if unit != "active"
             else "running" if current else "backoff" if mode == ("backoff",) else "queued")
    names = {}
    def take(items):
        result = []
        for q,s,_,_,_,t,i,name,_ in items[:3]:
            if name:
                names[q] = [None,name]
            label = {"failed":"failed","held":"blocked","no_page":"blocked",
                     "queued":"queued","running":"running"}.get(s,"done")
            result.append(task(q,t,label,seq=i))
        return result
    return dict(cohort="university_seeds",state=state,total=len(rows),completed=len(rows)-len(queued)-len(current),
                failed=counts["failed"],backlog=len(queued),active=len(current),
                current=take(current),recent=take(done),queued=take(queued),
                hours=history((r[5] for r in done if r[5]),now),tokenHours=bins,
                tokens=sum(bins),calls=calls,meteredCalls=metered,progressAt=done[0][5] if done else None,
                mainPool=b[2]["pools"].get("main",0),medicalPool=b[2]["pools"].get("medical",0),medicalCompleted=med_done,
                noSite=missing,structured=counts["structure"],withValues=counts["value"],empty=counts["empty"],
                held=counts["held"],noPage=counts["no_page"],reused=reused,newOutputs=new,
                allCalls=allcalls,allMeteredCalls=known,allTokens=spent,rankingNames=names)


def cycle_state(folder, members):
    """Do not infer the current rotation from the finished fill-10 backfill."""
    path = folder / "stage"
    cycle = path / "cycle.json"
    start = cycle.read_bytes()
    plan = decode(start)
    order = plan["order"]
    require(set(order) == members and len(order) == len(members), "campus rotation membership")
    completed, pending = [], []
    seen = []
    failures = 0
    for group in plan["batches"] + ([plan["active"]] if plan.get("active") else []):
        run = group["run"]
        require(re.fullmatch(r"cycle-[0-9]+-[A-Za-z0-9_+-]+",run), "unknown campus run")
        ids = group["qids"]
        require(ids==order[len(seen):len(seen)+len(ids)], "overlapping campus batches")
        final = group is not plan.get("active")
        if final:
            seen.extend(ids)
        report = path / "runs" / run / "report.json"
        if not report.is_file() and not final:
            pending = list(ids)
            break
        data = json.loads(report.read_bytes())
        require(run == data["run_id"], "wrong batch")
        results = data["results"]
        require([r["qid"] for r in results] == ids[:len(results)], "out of order batch")
        require(not final or (len(results)==len(ids) and not data.get("pending")), "unsettled batch")
        if not final:
            pending = ids[len(results):]
        for row in results:
            q = row["qid"]
            selected = row["detail"]["selected"]
            require(row["status"] in ("succeeded","failed","no_candidate") and
                    type(selected) is int and selected >= 0, "unknown campus outcome")
            file = report.parent / (q+".json")
            stamp = int((file if file.is_file() else report).stat().st_mtime)
            failures += row["status"] == "failed"
            completed.append((q,stamp,row["status"],selected))
    require(plan["offset"] == len(seen) and cycle.read_bytes() == start, "rotation changed")
    return plan, completed, pending, failures


def photos(now, root, folder, active, task, batch):
    members = union(root)
    plan, completed, pending, failures = cycle_state(folder,members)
    require(plan["ranking"]==live(root)[1]["files"]["inputs/ranking.json"], "changed campus catalog")
    unit = active("unirank-campus-discovery.service")
    busy = unit in ("active","activating","reloading")
    rows = [task(q,t,"failed" if status=="failed" else "done",photos=selected)
            for q,t,status,selected in completed]
    remaining = plan["order"][len(completed):]
    if busy and pending and remaining:
        rows.append(task(remaining[0],None,"running"))
        remaining = remaining[1:]
    rows.extend(task(q,None,"queued") for q in remaining)
    out = batch(rows,now)
    require(out["total"] == len(members) and out["failed"] == failures, "campus counts")
    if not busy and out["backlog"]:
        out["state"] = "attention" if unit=="failed" else "queued"
    out.update(cohort="ranked_university_union", photos=sum(r[3] for r in completed),
               succeeded=sum(r[2]=="succeeded" for r in completed),
               noCandidate=sum(r[2]=="no_candidate" for r in completed),
               withPhotos=sum(r[3]>0 for r in completed), dailyFailed=int(unit=="failed"),
               progressAt=max((r[1] for r in completed),default=None),
               confirmedOffset=plan["offset"], activeBatchPending=len(pending))
    stream_file = folder / "stream/stats.json"
    if stream_file.is_file():
        stream = decode(stream_file.read_bytes())
        out.update(published=stream["published"],publishedSchools=stream["schools"],
                   publishPending=stream["pending"],publishAt=stream["checked"],
                   publishErrors=max(stream.get("errors",0),stream.get("retrying",0)),reviewTotal=stream["total"])
    latest = folder / "stage/latest.json"
    if latest.is_file():
        daily = decode(latest.read_bytes())
        out.update(dailySelected=daily["totals"]["selected"],dailyPartial=int(daily["status"]=="partial"))
    return out
