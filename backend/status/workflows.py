"""Read existing execution evidence. No model calls, queue writes or event replay."""
from datetime import datetime
from pathlib import Path
import json
import os
import subprocess

ROOT = Path(os.environ.get("UNIRANK_DATA_ROOT", Path.home()/".local/share/unirank"))
PHOTO = Path(os.environ.get("CAMPUS_WORK_DIR", ROOT/"campus"))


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
    from backend.ranking.rosters import monitor as roster_scope
    return roster_scope.ranking(now,readonly,ROOT,active("unirank-ranking-full.service"),task,history)


def profiles(now):
    jobs, calls = [], []
    folder = Path(os.environ.get("STATUS_PROFILE_DIR", ROOT/"profiles"))
    for path in (folder/"state/schools").glob("*/status.json"):
        s = read(path)
        state = {"exported":"done","blocked":"blocked","failed":"failed",
                 "queued":"queued","running":"running"}[s["status"]]
        jobs.append(task(s["qid"],stamp(s["updated_at"]),state))
        for p in path.parent.glob("turn-*.json"):
            calls.append(read(p)["meta"])
    if not jobs:
        raise ValueError()
    # A bulk enqueue shares timestamps. Preserve the publisher's actual order.
    plan = folder/"queue.json"
    if plan.is_file():
        order = {q:i for i,q in enumerate(read(plan)["qids"])}
        from backend.ranking.rosters import monitor as roster_scope
        if set(order) != roster_scope.union(ROOT) or {j["school"] for j in jobs} != set(order) or len(jobs)!=len(order):
            raise ValueError("profile roster")
        jobs.sort(key=lambda x:order.get(x["school"],len(order)))
    else:
        jobs.sort(key=lambda x:x["at"])
    result = dict(batch(jobs,now), **usage(calls,now))
    result.update(exported=sum(j["result"]=="done" for j in jobs),
                  blocked=sum(j["result"]=="blocked" for j in jobs),
                  executionFailed=sum(j["result"]=="failed" for j in jobs))
    if plan.is_file() and (result["active"] or result["backlog"]) and active("unirank-profile-134.service") != "active":
        result["state"]="stopped"
        result["current"]=[]
        result["active"]=0
    return result


def photos(now):
    from backend.ranking.rosters import monitor as roster_scope
    return roster_scope.photos(now,ROOT,PHOTO,active,task,batch)


def translation_queue(db, now, news):
    """Count only approved, current, distinct targets. Never emit source text or job hashes."""
    from hashlib import sha256
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if os.environ.get("UNIRANK_ROSTER_ROOT"):
        from backend.ranking.rosters import monitor as roster_scope
        from backend.ranking.rosters.roster_client import decode, verified, membership, require

        bundle = roster_scope.live(ROOT)
        roster = decode(verified(bundle, "inputs/published.json"))
        members = {u["id"] for u in roster["universities"]}
        scope = bundle[1]["ranked_university_union"]
        require(len(members) == len(roster["universities"]) == scope["count"]
                and membership(members) == scope["qidDigest"], "news scope")
    else:
        roster = news/"roster.json"
        members = {u["id"] for u in read(roster)["universities"]} if roster.exists() else None
    held = {}
    if "translation_results" in tables:
        held = dict(db.execute("""SELECT job,state FROM translation_results
            WHERE state IN ('running','preview','review') ORDER BY rowid"""))
    ready, terminal, review, delayed = [], 0, 0, 0
    for kind, table, retry in [("title","news_titles","news_target_retry"),
                                ("summary","news_summaries","summary_target_retry")]:
        if table not in tables or kind=="summary" and "news_details" not in tables:
            continue
        source = ("SELECT qid,title AS original,language,publishedAt FROM news WHERE status='approved'"
                  if kind=="title" else
                  """SELECT n.qid,d.summary,n.language,n.publishedAt FROM news n JOIN news_details d
                  ON n.qid=d.qid AND n.url=d.url AND n.title=d.original
                  WHERE n.status='approved' AND d.summary IS NOT NULL""")
        targets = []
        if retry in tables:
            targets.append("LEFT JOIN "+retry+" r USING(qid,original,language,target)")
        else:
            targets.append("LEFT JOIN (SELECT 0 tries,0 next,0 gap) r ON 1")
        if kind=="title" and "news_retry" in tables:
            targets.append("LEFT JOIN news_retry a USING(qid,original,language)")
        else:
            targets.append("LEFT JOIN (SELECT 0 tries,0 next) a ON 1")
        gap = "r.gap" if kind=="title" else "0"
        rows = db.execute(f"""WITH items(qid,original,language,published) AS ({source}),
          targets(target) AS (VALUES ('en'),('ja'),('zh'))
          SELECT n.qid,n.original,n.language,t.target,coalesce(r.tries,a.tries,0),
                 max(coalesce(r.next,0),coalesce(a.next,0)),{gap},max(n.published)
          FROM items n CROSS JOIN targets t {' '.join(targets)}
          WHERE NOT (lower(substr(n.language,1,2))=t.target AND
            (t.target!='zh' OR lower(n.language) NOT IN ('zh-hant','zh-tw','zh-hk','zh-mo')))
          AND NOT EXISTS (SELECT 1 FROM {table} s WHERE s.qid=n.qid AND s.original=n.original
            AND s.language=n.language AND s.target=t.target)
          GROUP BY n.qid,n.original,n.language,t.target""")
        for q,text,lang,target,tries,due,gap,published in rows:
            if members is not None and q not in members:
                continue
            key = json.dumps([kind,q,text,lang,target],ensure_ascii=False,separators=(",",":"))
            state = held.get(sha256(key.encode()).hexdigest())
            if state=="running":
                continue
            if gap:
                terminal += 1
            elif state in ("preview","review") or kind=="summary" and tries>=3:
                review += 1
            elif due > now*1000:
                delayed += 1
            else:
                ready.append((published,kind,q,target,tries))
    ready.sort(reverse=True)
    return dict(backlog=sum(r[1]=="title" for r in ready),enqueued=len(ready),
                failed=terminal,reviewTotal=review,retries=delayed,
                queued=[task(q,None,"queued",target=l,kind=k,retries=n) for _,k,q,l,n in ready[:3]])


def translation(now, readonly, news, data):
    with readonly(news/"news.sqlite") as db:
        rows = db.execute("""SELECT qid,target,unixepoch(translatedAt) AS t,'title' FROM news_titles
          UNION ALL SELECT qid,target,unixepoch(translatedAt),'summary' FROM news_summaries
          ORDER BY t DESC""").fetchall()
        counts = translation_queue(db,now,news)
        metering = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='translation_calls'").fetchone():
            start = now//3600*3600-23*3600
            calls = db.execute("""SELECT finished/1000,input,output FROM translation_calls
                WHERE kind IN ('title','summary') AND sent=1 AND finished>=? AND finished<?""",
                (start*1000,(now+1)*1000)).fetchall()
            bins = [None]*24
            measured = 0
            for t,i,o in calls:
                if i is not None and o is not None:
                    index = (int(t)-start)//3600
                    bins[index] = (bins[index] or 0)+i+o
                    measured += 1
            metering = dict(calls=len(calls),meteredCalls=measured,tokenHours=bins)
    with readonly(news/"inference.sqlite") as db:
        running = [dict(kind=k,result="running") for k, in db.execute(
            "select kind from slots where expires>? and kind in ('title','summary')",(now*1000,))]
    return dict(state="stopped" if not data["translator"]["running"] else
                "running" if running else "queued" if counts["enqueued"] else
                "backoff" if counts["retries"] else "attention" if counts["failed"] or counts["reviewTotal"] else "idle",
                recent=[task(q,t,"done",target=l,kind=k) for q,l,t,k in rows[:3]],
                active=len(running),current=running,**counts,**metering,
                hours=history((r[2] for r in rows if r[2]),now))


def catalog_pool(release, home=None):
    path = (home or ROOT)/"public/data"/release/"manifest.json"
    try:
        count = json.loads(path.read_bytes())["selection"]["qualityPassedCount"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return count if type(count) is int and count > 0 else None


def discovery_four(now, db, data, labels=None, extra=()):
    coverage = db.execute("""SELECT updatedAt,total,attempted,active,ready,deferred
                             FROM discovery_coverage WHERE id=1""").fetchone()
    if not coverage:
        raise ValueError("Coverage not initialized")
    updated, total, attempted, sources, ready, deferred = coverage
    from backend.ranking.rosters import monitor as roster_scope
    if {r[0] for r in db.execute("select qid from discovery_roster")} != roster_scope.union(ROOT):
        raise ValueError("news roster")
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
        SELECT qid,finishedAt,status FROM discovery_events JOIN discovery_roster USING(qid)
        WHERE finishedAt IS NOT NULL AND finishedAt<? AND status!='running'
        ORDER BY finishedAt DESC,id DESC LIMIT 3""",(end,))]
    # A missing token pair is unknown, including when just one half was recorded.
    # Calls with a complete pair contribute their measured usage, including zero.
    hours, bins = [0]*24, [None]*24
    calls = metered = failed = 0
    for ended,status,n,tin,tout,in_scope in db.execute("""
        SELECT finishedAt,status,calls,inputTokens,outputTokens,qid IN (select qid from discovery_roster) FROM discovery_events
        WHERE finishedAt>=? AND finishedAt<? AND status!='running'""",(start,end)):
        i = (ended-start)//3600000
        if in_scope:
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
    def ledger(key, *args):
        from . import research_monitor
        return getattr(research_monitor, key)(*args)
    for key, fn in dict(ranking=lambda:ranking(now,readonly),profile=lambda:profiles(now),
                        research=lambda:ledger("research",now,readonly,ROOT),
                        refresh=lambda:ledger("refresh",now,readonly,ROOT,active("unirank-wiki-extract.service")),
                        cohorts=lambda:ledger("cohorts",ROOT),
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
