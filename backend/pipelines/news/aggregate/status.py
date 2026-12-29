"""Independent status sampler. Replay committed results with stable event IDs."""
import fcntl
import json
from datetime import datetime, timedelta, timezone
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time

from backend.status.metrics import event, record, verify
from backend.status.collection_stats import request_budget

MODULE = "news-aggregate"


def source_snapshot(db, root, now, running):
    day = datetime.fromtimestamp(now, timezone(timedelta(hours=8))).date().isoformat()
    mode, selected, due, busy = db.execute("SELECT mode,provider,due,busy FROM dispatcher WHERE id=1").fetchone()
    status = dict(at=now, day=day, nextMs=int(due), selected=selected, running=bool(running))
    # Same read-only projection as operations. Older installs keep heartbeats.
    try:
        status["http"] = request_budget(db, day, root.parent)
    except (ImportError, OSError, ValueError, TypeError, AttributeError, KeyError, sqlite3.Error):
        status["http"] = None
    queued = 0
    for provider, table, host in [('gdelt', 'rotation', 'api.gdeltproject.org'),
                                  ('google-rss', 'rss_rotation', 'news.google.com')]:
        total, first = db.execute(f"SELECT count(*),min(turn) FROM {table}").fetchone()
        remaining = db.execute(f"SELECT count(*) FROM {table} WHERE turn<?",
                               ((first//total+1)*total,)).fetchone()[0]
        enabled = provider == 'gdelt' or mode == 'rolling'
        if enabled:
            queued += remaining
        tasks, ok = db.execute("SELECT count(*),count(*) FILTER(WHERE reason IS NULL) FROM jobs "
                               "WHERE provider=? AND day=? AND phase='done'", (provider,day)).fetchone()
        sent = db.execute("SELECT count(*) FROM requests WHERE provider=? AND day=? AND kind='query'",
                          (provider,day)).fetchone()[0]
        latest = db.execute("SELECT d.http,d.outcome,d.finished_ms FROM diagnostics d JOIN requests r "
                            "ON d.request_id=r.rowid WHERE r.provider=? AND r.kind='query' ORDER BY r.rowid DESC LIMIT 1",
                            (provider,)).fetchone()
        backoff = db.execute("SELECT backoff FROM hosts WHERE host=?", (host,)).fetchone()
        results = dict(db.execute("SELECT result,count(*) FROM candidates WHERE provider=? AND day=? "
                                  "GROUP BY result", (provider,day)))
        status[provider] = dict(enabled=enabled, remaining=remaining, sent=sent, tasks=tasks, ok=ok,
                                added=results.get('added',0), duplicate=results.get('duplicate',0),
                                quarantine=results.get('quarantine',0), lastHttp=latest[0] if latest else None,
                                lastResult=latest[1] if latest else None, lastMs=int(latest[2]) if latest else None,
                                backoffMs=int(backoff[0]) if backoff else 0)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='original_checks'").fetchone():
        status["originals"] = {
            "matches": dict(db.execute("SELECT reason,count(*) FROM original_matches WHERE day=? GROUP BY reason",(day,))),
            "checks": dict(db.execute("SELECT result,count(*) FROM original_checks WHERE checked=? GROUP BY result",(day,))),
        }
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='view' AND name='original_queue'").fetchone():
            current = now*1000
            count, schools, deadline, expired = db.execute(
                "SELECT count(DISTINCT url) FILTER (WHERE expires>?),count(DISTINCT qid) FILTER (WHERE expires>?),"
                "min(expires) FILTER (WHERE expires>?),count(DISTINCT url) FILTER (WHERE expires<=?) FROM original_queue",
                (current,current,current,current)).fetchone()
            status["originals"].update(queued=count,schools=schools,firstExpiryMs=deadline,expired=expired,
                indexes=dict(db.execute("SELECT result,count(*) FROM newsroom_cache GROUP BY result")))
            if mode=='rolling':
                queued += count
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='gnews_overlap'").fetchone():
        comparisons = db.execute('SELECT status,metrics FROM gnews_runs WHERE day=?',(day,)).fetchall()
        ok = [json.loads(r) for result,r in comparisons if result=='ok']
        shared = db.execute("SELECT count(*) FROM gnews_overlap o JOIN candidates c USING(day,qid,n) "
                            "WHERE c.provider='google-rss' AND c.result='added' AND o.day=?",(day,)).fetchone()[0]
        status["gnews"] = dict(compared=len(ok),failed=len(comparisons)-len(ok),sharedPending=shared,
            **{k:sum(row.get(k,0) for row in ok) for k in
               ('entries','returned','eligible','shared','owned','opaque','schoolLinks','onlyPython','onlyNode','blockedHead')})
    temp = root / "sources.tmp"
    temp.write_text(json.dumps(status,separators=(',',':')))
    temp.replace(root / "sources.json")
    return queued, int(bool(running and busy))


def sample(root, store, now):
    with (root / "pilot.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            active = 0
            fcntl.flock(lock, fcntl.LOCK_UN)
        except BlockingIOError:
            active = 1
    backlog = 0
    events = []
    since = {"task": now-7*86400, "output": now-7*86400}
    if store.exists():
        with closing(sqlite3.connect(f"file:{store}?mode=ro", uri=True)) as recorded:
            if recorded.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone():
                for kind, at in recorded.execute(
                    "SELECT kind,max(at) FROM events WHERE module=? AND kind IN ('task','output') GROUP BY kind", (MODULE,)
                ):
                    since[kind] = max(since[kind], at-60)
    path = root / "pilot.sqlite"
    if path.exists():
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            backlog = db.execute("SELECT count(*) FROM news WHERE status='pending'").fetchone()[0]
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='dispatcher'").fetchone() and db.execute(
                    "SELECT 1 FROM dispatcher WHERE id=1").fetchone():
                queued, active = source_snapshot(db, root, now, active)
                backlog += queued + db.execute("SELECT count(*) FROM jobs WHERE phase='staged'").fetchone()[0]
            elif db.execute("SELECT 1 FROM sqlite_master WHERE name='rotation'").fetchone():
                # Remaining schools in this sweep plus staged checks and pending reviews.
                size, first = db.execute("SELECT count(*),min(turn) FROM rotation").fetchone()
                if size:
                    backlog += db.execute("SELECT count(*) FROM rotation WHERE turn<?",
                                          ((first // size + 1) * size,)).fetchone()[0]
                backlog += db.execute("SELECT count(*) FROM jobs WHERE phase='staged'").fetchone()[0]
            for day, provider, school, reason, at in db.execute(
                "SELECT day,provider,qid,reason,at FROM jobs WHERE phase='done' AND at>=?", (since["task"],)
            ):
                events.append(event(MODULE, "task", f"{day}/{provider}/{school}", at=int(at), ok=reason is None))
            for day, provider, school, n, at in db.execute(
                "SELECT day,provider,qid,n,at FROM candidates WHERE result='added' AND at>=?", (since["output"],)
            ):
                events.append(event(MODULE, "output", f"{day}/{provider}/{school}/{int(n)}", at=int(at), action="added"))
    with closing(sqlite3.connect(store, timeout=5)) as out:
        replays = []
        with out:
            record(out, event(MODULE, "heartbeat", now, at=now, active=active, backlog=backlog))
            for item in events:
                if not record(out, item):
                    replays.append(item)
        # A conflicting replay must not roll back the heartbeat or unrelated results.
        for item in replays:
            verify(out, item)


if __name__ == "__main__" and os.environ.get("STATUS_ENABLED") == "1":
    sample(Path(os.environ["NEWS_AGGREGATE_ROOT"]) / "state", Path(os.environ["STATUS_DB"]), int(time.time()))
