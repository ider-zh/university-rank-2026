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
    jobs.sort(key=lambda x:x["at"])
    return dict(batch(jobs,now), **usage(calls,now))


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


def discovery_four(now, db, data):
    # Roster/coverage/events/queue schema. Counters come from the news-side aggregate
    # row; recent work, leases and usage come from dispatch events. The queue order is
    # the dispatch position, not retry time.
    cov = db.execute("""SELECT release,updatedAt,total,attempted,active,ready,deferred,running
                       FROM discovery_coverage ORDER BY updatedAt DESC LIMIT 1""").fetchone()
    if not cov:
        raise ValueError()
    release, updated_ms, total_c, attempted, sources, ready, deferred, _running = cov
    roster = db.execute("SELECT count(DISTINCT qid) FROM discovery_roster").fetchone()[0]
    queue = [task(qid, None, "queued") for qid, in db.execute(
        "SELECT qid FROM discovery_queue ORDER BY position LIMIT 3")]
    live, finished, usage_bins = [], [], [0]*24
    for qid, started, ended, status, lease, tin, tout in db.execute(
            """SELECT qid,startedAt,finishedAt,status,leaseUntil,inputTokens,outputTokens
               FROM discovery_events"""):
        if status == "running" and (lease or 0) > now*1000:
            live.append(task(qid, int((started or now*1000))//1000, "running"))
        if ended:
            at = int(ended)//1000
            result = "done" if status in ("active", "done", "succeeded") else "failed"
            item = task(qid, at, result)
            finished.append((int(ended), at, item))
            tokens = (tin or 0) + (tout or 0)
            if tokens:
                age = now//3600 - at//3600
                if 0 <= age < 24:
                    usage_bins[23-age] += tokens
    finished.sort(key=lambda x: x[0], reverse=True)
    return dict(state="stopped" if not data["translator"]["running"] else
                "running" if live else "queued" if ready or queue else "idle",
                total=roster or total_c, completed=attempted,
                failed=sum(item["result"] == "failed" for _, _, item in finished),
                sources=sources, backlog=ready, retries=deferred,
                active=len(live), current=live, queued=queue,
                recent=[x[2] for x in finished[:3]],
                hours=history((at for _, at, _ in finished), now),
                tokenHours=usage_bins, tokens=None)


def discovery(now, readonly, news, data, pool=None):
    # Per-school source checks. Coverage is reported against the ranked pool and the
    # queue that has been seeded from it, so the page never implies a fixed total.
    with readonly(news/"discovery.sqlite") as db:
        tables = {r[0] for r in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        if {"discovery_roster", "discovery_coverage",
                "discovery_events", "discovery_queue"} <= tables:
            return discovery_four(now, db, data)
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


def sample(now, readonly, news, data):
    out = {}
    for key, fn in dict(ranking=lambda:ranking(now,readonly),profile=lambda:profiles(now),
                        discovery=lambda:discovery(now,readonly,news,data),
                        translation=lambda:translation(now,readonly,news,data),
                        campus=lambda:photos(now)).items():
        try:
            out[key] = dict(fn(),at=now)
        except Exception as exc:
            print("workflow sampler",key,type(exc).__name__)
            out[key] = dict(state="missing",at=now)
    out["website"] = dict(state="unconnected",at=now)
    return out
