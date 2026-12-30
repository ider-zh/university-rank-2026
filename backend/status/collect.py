"""Host-side read-only sampler. Only numeric aggregates leave the private state directory."""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from .sources import STATE, checked, save
from . import alumni, collection_stats

HOME = Path.home()
NEWS = Path(os.environ.get("NEWS_DATA_DIR", HOME/".local/share/unirank-news"))
CAMPUS = Path(os.environ.get("CAMPUS_HOME", HOME/".local/share/unirank-campus"))
AGGREGATE = Path(os.environ.get(
    "NEWS_AGGREGATE_ROOT", HOME/".local/share/unirank-news-aggregate"))
MODULES = json.loads(Path(__file__).with_name("modules.json").read_bytes())


def midnight(now):
    return (now+28800)//86400*86400-28800


def readonly(path):
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=2)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return closing(db)


def digest(row):
    return sha256(json.dumps(row).encode()).digest()


def inventory(db, rows, now):
    # A new baseline never turns existing records into additions.
    db.executescript("""
      CREATE TABLE IF NOT EXISTS inventory(id BLOB PRIMARY KEY, revision BLOB);
      CREATE TABLE IF NOT EXISTS changes(id BLOB, kind TEXT, at INTEGER,
                                         UNIQUE(id,kind,at));
      CREATE TABLE IF NOT EXISTS baseline(at INTEGER);
    """)
    first = db.execute("SELECT min(at) FROM baseline").fetchone()[0]
    if first is None:
        db.execute("INSERT INTO baseline VALUES(?)", (now,))
    for key, revision in rows:
        prior = db.execute("SELECT revision FROM inventory WHERE id=?", (key,)).fetchone()
        if prior and prior[0] == revision:
            continue
        if first is not None:
            db.execute("INSERT OR IGNORE INTO changes VALUES(?,?,?)",
                       (key, "updated" if prior else "added", now))
        db.execute("INSERT OR REPLACE INTO inventory VALUES(?,?)", (key, revision))
    def count(kind):
        return db.execute("SELECT count(DISTINCT id) FROM changes WHERE kind=? AND at>=?",
                          (kind, midnight(now))).fetchone()[0]
    return dict(start=first or now, added=count("added"), updated=count("updated"))


def news(now):
    with readonly(NEWS/"news.sqlite") as src:
        rows = [(digest(row[:2]),digest(row[2:])) for row in src.execute(
            """SELECT qid,url,title,language,publishedAt,source,sourceType FROM news
               WHERE status='approved'""")]
        last = src.execute("SELECT max(unixepoch(updatedAt)) FROM refresh").fetchone()[0]
    with closing(sqlite3.connect(STATE/"history.db")) as db, db:
        return dict(total=len(rows), last=last, **inventory(db, rows, now))


def translation(now):
    with readonly(NEWS/"news.sqlite") as db:
        total, today, last = db.execute("""
          SELECT count(*),coalesce(sum(t>=?),0),max(t) FROM (
          SELECT unixepoch(translatedAt) t FROM news_titles UNION ALL
          SELECT unixepoch(translatedAt) FROM news_summaries)""",(midnight(now),)).fetchone()
        from .workflows import translation_queue
        backlog = translation_queue(db,now,NEWS)["backlog"]
    return dict(total=total, today=today, last=last, backlog=backlog)


def discovery(now):
    with readonly(NEWS/"discovery.sqlite") as db:
        row = db.execute("""
          SELECT count(*),count(json_extract(data,'$.attemptedAt')),
            sum(json_extract(data,'$.status')='active'),
            sum(json_extract(data,'$.status')='quarantined'),
            max(json_extract(data,'$.attemptedAt'))/1000,
            max(json_extract(data,'$.lastSuccess'))/1000
          FROM discovery WHERE release=?""", (os.environ["CATALOG"],)).fetchone()
    total, tried, active, quarantine, heartbeat, last = row
    if not total:
        raise ValueError()
    return dict(tasks=tried, backlog=total-tried, ok=active, anomalies=quarantine,
                heartbeat=heartbeat, last=last)


def slots(now):
    with readonly(NEWS/"inference.sqlite") as db:
        return dict(active=db.execute("SELECT count(*) FROM slots WHERE expires>?",(now*1000,)).fetchone()[0])


def photos(now):
    # Exclude benchmark/control runs. Only successful reviews belong to the inventory.
    changes = {}
    for name in ("gallery","restored","verified","ratings"):
        path = CAMPUS/(name+".jsonl")
        if not path.exists():
            continue
        with path.open() as f:
            for line in f:
                rec = json.loads(line)
                if not rec.get("sha256") or not rec.get("result"):
                    continue
                done = int(datetime.fromisoformat(rec["started"]).timestamp()+rec["ms"]/1000)
                revisions = changes.setdefault(rec["sha256"], {})
                key = digest(rec["result"])
                revisions[key] = min(done, revisions.get(key, done))
    history = [sorted(revs.values()) for revs in changes.values()]
    day = midnight(now)
    return dict(start=min(h[0] for h in history), last=max(h[-1] for h in history),
                total=len(history), added=sum(h[0]>=day for h in history),
                updated=sum(len(h)>1 and h[-1]>=day for h in history))


def service(name):
    if name in ("unirank-news-collector-1", "unirank-news-translator-1"):
        unit = name.removesuffix("-1") + ".service"
        if (HOME/".config/systemd/user"/unit).is_file():
            return int(subprocess.run(["systemctl","--user","is-active","--quiet",unit],
                                      timeout=3,stderr=subprocess.DEVNULL).returncode == 0)
    return int(subprocess.check_output(["docker","inspect","--format","{{.State.Status}}",name],
                                       timeout=3,stderr=subprocess.DEVNULL).strip()==b"running")


def module(name, now):
    path = Path(os.environ.get("STATUS_DB", STATE/"events.db"))
    if not path.exists():
        return {"state":"pending"}
    with readonly(path.resolve()) as db:
        beat = db.execute("""SELECT at,json_extract(data,'$.active'),json_extract(data,'$.backlog')
            FROM events WHERE module=? AND kind='heartbeat' ORDER BY at DESC LIMIT 1""",(name,)).fetchone()
        start, last = db.execute("""SELECT min(at),max(at) FILTER (WHERE kind='task' AND json_extract(data,'$.ok'))
            FROM events WHERE module=?""",(name,)).fetchone()
        if not start:
            return {"state":"pending"}
        tasks, ok, tokens, added, updated = db.execute("""
          SELECT count(*) FILTER (WHERE kind='task'),
            count(*) FILTER (WHERE kind='task' AND json_extract(data,'$.ok')),
            sum(json_extract(data,'$.tokens')) FILTER (WHERE kind='usage'),
            sum(coalesce(json_extract(data,'$.count'),1)) FILTER (WHERE kind='output' AND json_extract(data,'$.action')='added'),
            sum(coalesce(json_extract(data,'$.count'),1)) FILTER (WHERE kind='output' AND json_extract(data,'$.action')='updated')
          FROM events WHERE module=? AND at>=? AND at<=?""",(name,midnight(now),now)).fetchone()
        result = dict(start=start,last=last,tasks=tasks,ok=ok,tokens=tokens,added=added,updated=updated)
        if beat:
            result.update(heartbeat=beat[0],active=beat[1],backlog=beat[2])
        return result


def snapshot(now, labels=None):
    result = {}
    jobs = dict(news=news,translation=translation,slots=slots,photos=photos)
    for name, spec in MODULES.items():
        if spec["mode"]=="events":
            jobs[name] = lambda t, key=name: module(key,t)
    for name in ["catalog","model"]:
        jobs[name] = lambda t, key=name: checked(key,json.loads((STATE/(key+".json")).read_bytes()))
    for name, container in dict(api="unirank-news-api",collector="unirank-news-collector-1",
                                translator="unirank-news-translator-1").items():
        jobs[name] = lambda t, key=container: dict(running=service(key))
    for name, job in jobs.items():
        try:
            item = job(now)
            assert all(type(v) is int and 0<=v<2**53 or v is None or k=="state" and v=="pending"
                       for k,v in item.items())
            result[name] = dict({"at":now}, **item)
        except Exception:
            result[name] = {"state":"missing"}
    from .workflows import sample
    result["workflows"] = sample(now, readonly, NEWS, result, labels)
    alumni.attach(result, now, Path(os.environ.get("STATUS_DB", STATE/"events.db")), readonly)
    flow = result["workflows"]["discovery"]
    if "coverageAt" in flow:
        result["discovery"] = dict(at=now,tasks=flow["completed"],ok=flow["sources"],
            backlog=flow["backlog"],anomalies=flow["failed"],heartbeat=flow["coverageAt"])
    elif "enqueued" in flow:
        try:
            result["discovery"] = dict(at=now,**discovery(now))
        except Exception:
            result["discovery"] = {"state":"missing"}
    else:
        result["discovery"] = {"state":"missing"}
    try:
        aggregate_labels = collection_stats.roster_labels(AGGREGATE)
        aggregate_labels.update(labels or {})
        collections = collection_stats.sample(now, AGGREGATE, aggregate_labels)
        with closing(sqlite3.connect(STATE/"history.db")) as history_db, history_db:
            collection_stats.save_history(history_db, now, collections)
            collection_stats.attach_history(history_db, now, collections)
        result["collections"] = collections
    except Exception as exc:
        print("collection sampler", type(exc).__name__)
        result["collections"] = {
            name: {"at": now, "day": collection_stats.beijing_day(now), "state": "missing"}
            for name in collection_stats.PROVIDERS}
    return result


def save_snapshot(path, result, labels):
    # A separate local allowlist binds only visible school IDs to roster names.
    # It is never a public route. A mismatched pair falls back to static labels.
    if labels:
        save(path.with_name("news-labels.json"),labels)
        result["newsLabelsHash"] = sha256(path.with_name("news-labels.json").read_bytes()).hexdigest()
    collection_qids = set()
    collections = result.get("collections")
    if isinstance(collections, dict):
        for item in collections.values():
            if not isinstance(item, dict):
                continue
            for key in ("schools", "anomalies"):
                for row in item.get(key, [])[:200]:
                    if isinstance(row, dict) and isinstance(row.get("qid"), str):
                        collection_qids.add(row["qid"])
    if collection_qids:
        all_labels = collection_stats.roster_labels(AGGREGATE)
        all_labels.update(labels or {})
        chosen = {qid: all_labels[qid] for qid in collection_qids
                  if qid in all_labels and isinstance(all_labels[qid], list)}
        if chosen and len(chosen) <= 500:
            label_path = path.with_name("collection-labels.json")
            save(label_path, chosen)
            result["collectionLabelsHash"] = sha256(label_path.read_bytes()).hexdigest()
    save(path,result)


if __name__ == "__main__":
    os.umask(0o077)
    (STATE/"public").mkdir(parents=True, exist_ok=True)
    labels = {}
    save_snapshot(STATE/"public"/"snapshot.json",snapshot(int(time.time()),labels),labels)
