"""Read existing execution evidence. No model calls, queue writes or event replay."""
from datetime import datetime
from pathlib import Path
import json
import os
import subprocess

ROOT = Path.home()/".local/share/unirank"
PHOTO = ROOT.parent/"unirank-campus/discovery-20261221-blind"


def read(p):
    return json.loads(p.read_bytes())


def stamp(t):
    return int(datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp())


def active(unit):
    return subprocess.check_output(["systemctl", "--user", "show", unit, "-p", "ActiveState",
                                    "--value"], text=True, timeout=3).strip()


def history(times, now):
    bins = [0]*24
    for t in times:
        age = now//3600 - int(t)//3600
        if 0 <= age < 24:
            bins[23-age] += 1
    return bins


def usage(records, now):
    calls = {}
    for item in records:
        usage = item["tokens"]
        key = item["call_id"]
        pair = (item["ended_ms"]//1000, usage["input"] + usage["output"])
        if not key or calls.setdefault(key, pair) != pair:
            raise ValueError("conflicting call")
    if not calls:
        return {}
    bins = [0]*24
    for t, n in calls.values():
        age = now//3600 - t//3600
        if 0 <= age < 24:
            bins[23-age] += n
    return dict(tokens=sum(bins), tokenHours=bins, calls=len(calls))


def task(qid, at=None, result=None, **kw):
    return dict(school=qid, at=at, result=result, **kw)


def batch(rows, now):
    finished = sorted((x for x in rows if x["result"] in ("done","failed","blocked")),
                      key=lambda x:x["at"], reverse=True)
    running = [x for x in rows if x["result"]=="running"]
    waiting = [x for x in rows if x["result"]=="queued"]
    failed = sum(x["result"]!="done" for x in finished)
    return dict(state="running" if running else "queued" if waiting else "attention" if failed else "complete",
                total=len(rows), completed=len(finished), failed=failed,
                recent=finished[:3], current=running, active=len(running), queued=waiting[:3],
                backlog=len(waiting), hours=history((x["at"] for x in finished), now))


def ranking(now, readonly):
    root = ROOT/"wiki-extract/global-20261207-r1"
    jobs, calls = {}, []
    for phase in ("trial","pilot"):
        path = root/phase
        with readonly(path/"state/queue/queue.db") as db:
            for q, s, t, lease in db.execute("select qid,status,updated_at,lease_expires_at from messages order by first_seen,qid"):
                state = "done" if s=="done" else "failed" if s=="dead" else (
                    "running" if s=="leased" and (lease or 0)>now else "queued")
                jobs[q] = task(q, int(t), state)
        for kind in ("facts","tags","profile"):
            calls.extend(read(p)["provenance"] for p in (path/"cache"/kind).glob("*.json"))
    if not jobs:
        raise ValueError()
    for i,q in enumerate(sorted(jobs),1):
        jobs[q]["seq"]=i
    return dict(batch(list(jobs.values()),now), **usage(calls,now))


def profiles(now):
    jobs, calls = [], []
    for path in (ROOT/"school-profile-134/state/schools").glob("*/status.json"):
        s = read(path)
        state = {"exported":"done","blocked":"blocked","failed":"failed",
                 "queued":"queued","running":"running"}[s["status"]]
        jobs.append(task(s["qid"],stamp(s["updated_at"]),state))
        for p in path.parent.glob("turn-*.json"):
            calls.append(read(p)["meta"])
    if not jobs:
        raise ValueError()
    # A bulk enqueue shares timestamps. Preserve the publisher's actual order.
    plan = ROOT/"school-profile-134/queue.json"
    if plan.is_file():
        order = {q:i for i,q in enumerate(read(plan)["qids"])}
        jobs.sort(key=lambda x:order.get(x["school"],len(order)))
    else:
        jobs.sort(key=lambda x:x["at"])
    result = dict(batch(jobs,now), **usage(calls,now))
    if plan.is_file() and (result["active"] or result["backlog"]) and active("unirank-profile-134.service") != "active":
        result["state"]="stopped"
        result["current"]=[]
        result["active"]=0
    return result


def photos(now):
    folder = PHOTO/"fill10-20261221"
    plan = read(folder/"plan.json")["schools"]
    state = read(folder/"state.json")
    progress = read(folder/"progress.json")
    live = active("unirank-campus-fill10-20261221.service")
    group = state.get("active") or {}
    todo = list(group.get("qids",[]))
    done = dict(state["done"])
    run = group.get("id")
    for q in todo[:]:
        p = PHOTO/"stage/runs"/run/(q+".json")
        if p.is_file():
            x = read(p)
            done[q] = dict(run=run,status=x["status"],selected=x["detail"]["selected"])
            todo.remove(q)
    rows = []
    for q, d in done.items():
        if not d.get("run"):
            continue
        p = PHOTO/"stage/runs"/d["run"]/(q+".json")
        if not p.is_file():
            p = p.parent/"report.json"
        rows.append(task(q,int(p.stat().st_mtime),"done" if d["status"]=="succeeded"
                         else "failed", photos=d["selected"]))
    if live=="active" and progress["phase"]=="running" and todo:
        rows.append(task(todo.pop(0),None,"running"))
    rows.extend(task(q,None,"queued") for q in todo+[x["qid"] for x in plan
                if x["qid"] not in done and x["qid"] not in group.get("qids",[])])
    out = batch(rows,now)
    out.update(total=len(plan),completed=len(done),photos=sum(x["selected"] for x in done.values()),
               progressAt=stamp(progress["at"]), dailyFailed=int(active("unirank-campus-discovery.service")=="failed"))
    out['withPhotos']=sum(int(d.get('selected',0)>0) for d in done.values())
    try:
        stream=read(PHOTO/'stream/stats.json')
        out.update(published=stream['published'],publishedSchools=stream['schools'],
                   publishPending=stream['pending'],publishAt=stream['checked'],
                   publishErrors=max(stream.get('errors',0),stream.get('retrying',0)),reviewTotal=stream['total'])
    except (OSError,ValueError,KeyError,TypeError):
        pass
    try:
        daily=read(PHOTO/'stage/latest.json')
        out.update(dailySelected=daily['totals']['selected'],dailyPartial=int(daily['status']=='partial'))
    except (OSError,ValueError,KeyError,TypeError):
        pass
    if live!="active" and out["backlog"]:
        out["state"]="stopped"
    return out


def translation(now, readonly, news, data):
    with readonly(news/"news.sqlite") as db:
        rows = db.execute("""SELECT qid,target,unixepoch(translatedAt) AS t,'title' FROM news_titles
          UNION ALL SELECT qid,target,unixepoch(translatedAt),'summary' FROM news_summaries
          ORDER BY t DESC""").fetchall()
        waiting = db.execute("""WITH targets(target) AS (VALUES ('en'),('ja'),('zh'))
          SELECT n.qid,t.target,r.tries,r.next FROM news n CROSS JOIN targets t
          LEFT JOIN news_retry r ON r.qid=n.qid AND r.original=n.title AND r.language=n.language
          WHERE n.status='approved'
          AND NOT (lower(substr(n.language,1,2))=t.target AND
          (t.target!='zh' OR lower(n.language) NOT IN ('zh-hant','zh-tw','zh-hk','zh-mo')))
          AND NOT EXISTS (SELECT 1 FROM news_titles s WHERE s.qid=n.qid AND s.original=n.title
          AND s.language=n.language AND s.target=t.target)
          GROUP BY n.qid,n.title,n.language,t.target ORDER BY
          CASE WHEN r.next>? THEN r.next ELSE 0 END,max(n.publishedAt) DESC LIMIT 3""",(now*1000,)).fetchall()
    with readonly(news/"inference.sqlite") as db:
        running = [dict(kind=k,result="running") for k, in db.execute(
            "select kind from slots where expires>? and kind in ('title','summary')",(now*1000,))]
    backlog=data["translation"]["backlog"]
    delayed=bool(waiting and (waiting[0][3] or 0)>now*1000)
    return dict(state="stopped" if not data["translator"]["running"] else
                "running" if running else "backoff" if delayed else "queued" if backlog else "idle",
                recent=[task(q,t,"done",target=l,kind=k) for q,l,t,k in rows[:3]],
                active=len(running),current=running,backlog=backlog,
                queued=[task(q,None,"queued",target=l,kind="title",retries=n,
                             retryAt=t//1000 if t and t>now*1000 else None) for q,l,n,t in waiting],
                hours=history((r[2] for r in rows if r[2]),now))


def catalog_pool(release, home=None):
    # Denominator for ranked coverage. Read the release manifest every sample so a new
    # catalog carries its own count; never hardcode it. Any local copy of that release
    # is equivalent, so a stale release directory still reports the right number.
    home = home or Path.home()
    paths = [home/"project/unirank-news/public/data"/release/"manifest.json"]
    paths += sorted((home/"project/unirank-releases").glob("*/dist/data/"+release+"/manifest.json"))
    for path in reversed(paths):
        try:
            count = json.loads(path.read_bytes())["selection"]["qualityPassedCount"]
        except Exception:
            continue
        if type(count) is int and count > 0:
            return count
    return None


def discovery_four(now, db, data, labels=None, extra=()):
    coverage = db.execute("""SELECT updatedAt,total,attempted,active,ready,deferred
                             FROM discovery_coverage WHERE id=1""").fetchone()
    if not coverage:
        raise ValueError("Coverage not initialized")
    updated, total, attempted, sources, ready, deferred = coverage
    count, unique = db.execute("SELECT count(*),count(DISTINCT qid) FROM discovery_roster").fetchone()
    if not total or total != count or unique != total or not all(
            type(v) is int and 0 <= v <= total for v in (attempted,sources,ready,deferred)):
        raise ValueError("Inconsistent discovery roster")
    ms = now * 1000
    start = (now//3600 - 23)*3600000
    end = ms + 1000
    live = [task(q, started//1000, "running",until=lease) for q,started,lease in db.execute("""
        SELECT e.qid,e.startedAt,e.leaseUntil FROM discovery_events e JOIN discovery_roster USING(qid)
        WHERE e.status='running' AND e.finishedAt IS NULL AND e.leaseUntil>?
        ORDER BY e.startedAt,e.id""",(ms,))]
    queue = [task(q,None,"queued") for q, in db.execute("""
        SELECT q.qid FROM discovery_queue q JOIN discovery_roster USING(qid)
        WHERE NOT EXISTS (SELECT 1 FROM discovery_events e WHERE e.qid=q.qid
            AND e.status='running' AND e.finishedAt IS NULL AND e.leaseUntil>?)
        ORDER BY q.position LIMIT 3""",(ms,))]
    recent = [task(q,ended//1000,"done" if status=="active" else status)
              for q,ended,status in db.execute("""
        SELECT qid,finishedAt,status FROM discovery_events
        WHERE finishedAt IS NOT NULL AND finishedAt<? AND status!='running'
        ORDER BY finishedAt DESC,id DESC LIMIT 3""",(end,))]
    # A missing token pair is unknown, including when just one half was recorded.
    # Calls with a complete pair contribute their measured usage, including zero.
    hours, bins = [0]*24, [None]*24
    calls = metered = failed = 0
    for ended,status,n,tin,tout in db.execute("""
        SELECT finishedAt,status,calls,inputTokens,outputTokens FROM discovery_events
        WHERE finishedAt>=? AND finishedAt<? AND status!='running'""",(start,end)):
        i = (ended-start)//3600000
        hours[i] += 1
        failed += status != "active"
        if type(n) is not int or n < 0:
            raise ValueError("Invalid discovery call count")
        calls += n
        if n and all(type(v) is int and v >= 0 for v in (tin,tout)):
            bins[i] = (bins[i] or 0) + tin + tout
            metered += n
    if labels is not None:
        keys = {x["school"] for x in recent + live + queue} | set(extra)
        for key in keys:
            row = db.execute("SELECT zh,en FROM discovery_roster WHERE qid=?",(key,)).fetchone()
            if row:
                labels[key] = list(row)
    return dict(state="stopped" if not data["translator"]["running"] else
                "running" if live else "queued" if ready else "backoff" if deferred else "idle",
                total=total, completed=attempted, sources=sources, failed=failed, coverageAt=updated//1000,
                backlog=ready, retries=deferred, active=len(live), current=live, queued=queue,
                recent=recent, hours=hours, calls=calls, meteredCalls=metered,
                tokenHours=bins, tokens=sum(v for v in bins if v is not None) if metered else None)


def discovery(now, readonly, news, data, pool=None, labels=None, extra=()):
    with readonly(news/"discovery.sqlite") as db:
        # collect.readonly already starts a transaction. Keep the same snapshot
        # for schema detection, coverage, dispatch order, usage and label lookups.
        if not db.in_transaction:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"discovery_roster","discovery_coverage","discovery_events","discovery_queue"}
        if required & tables:
            if not required <= tables:
                raise ValueError("Incomplete discovery schema")
            return discovery_four(now, db, data, labels, extra)
        release = os.environ.get("CATALOG") or db.execute(
            "SELECT release FROM discovery GROUP BY release ORDER BY count(*) DESC LIMIT 1").fetchone()[0]
        rows = db.execute("SELECT qid,data FROM discovery WHERE release=?", (release,)).fetchall()
    if not rows:
        raise ValueError()
    ranked = pool if pool is not None else catalog_pool(release)
    done, live, due, retries, tried, failed = [], [], [], 0, 0, 0
    ms = now*1000
    for qid, raw in rows:
        d = json.loads(raw)
        at = d.get("attemptedAt")
        leased = (d.get("leaseUntil") or 0) > ms
        if at:
            tried += 1
        if d.get("status") == "quarantined":
            failed += 1
        if leased:
            live.append(task(qid, None, "running"))
        if at and d.get("status") in ("active", "quarantined"):
            done.append(task(qid, int(at)//1000, "done" if d.get("status")=="active" else "failed"))
        if (d.get("nextRetry") or 0) > ms:
            retries += 1
        elif at and not leased:
            due.append(task(qid, None, "queued"))
    done.sort(key=lambda x:x["at"], reverse=True)
    due.sort(key=lambda x:x["school"])
    return dict(state="stopped" if not data["translator"]["running"] else
                "running" if live else "queued" if due else "idle",
                total=ranked or len(rows), completed=tried, failed=failed,
                enqueued=len(rows),
                active=len(live), current=live, backlog=len(due), queued=due[:3],
                retries=retries, recent=done[:3], tokens=None,
                hours=history((x["at"] for x in done), now))


def sample(now, readonly, news, data, labels=None):
    out = {}
    def news_discovery():
        translation_tasks = out.get("translation",{})
        extra = [item["school"] for group in ("recent","current","queued")
                 for item in translation_tasks.get(group,[])[:3] if "school" in item]
        return discovery(now,readonly,news,data,labels=labels,extra=extra)
    for key, fn in dict(ranking=lambda:ranking(now,readonly),profile=lambda:profiles(now),
                        translation=lambda:translation(now,readonly,news,data),
                        discovery=news_discovery,
                        campus=lambda:photos(now)).items():
        try:
            out[key] = dict(fn(),at=now)
        except Exception as exc:
            print("workflow sampler",key,type(exc).__name__)
            out[key] = dict(state="missing",at=now)
    out["website"] = dict(state="unconnected",at=now)
    return out
