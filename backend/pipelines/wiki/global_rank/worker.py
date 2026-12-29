"""One writer, bounded batches, durable per-school checkpoints. No old queue writes."""

import json
import os
import sqlite3
import sys
import time
import traceback

from ..adapters import MissingPage, RateLimited, SettlementPending
from ..status_events import BatchEvents
from . import lifecycle
from .engine import (
    AdapterError,
    Cool,
    Hold,
    Paid,
    extract,
    load_ok,
    now,
    set_pause,
)
from .seed import batch_root, check, load


def state(c, k, default="0"):
    return (c.execute("select value from control where key=?", (k,)).fetchone() or [default])[0]


def put(c, k, v):
    c.execute("insert or replace into control values(?,?)", (k, str(v)))


def start():
    import fcntl

    ROOT = batch_root()
    os.umask(0o077)
    check(__debug__ and sys.argv[1:] in [["canary"], ["serve"]], "mode")
    canary = sys.argv[1] == "canary"
    check(
        os.getenv("UNIRANK_WIKI_LIVE") == "1" and not os.getenv("UNIRANK_WIKI_LOOPBACK"),
        "dispatch disabled",
    )
    lock = (ROOT / "worker.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    c = sqlite3.connect((ROOT / "queue.db").as_uri() + "?mode=rw", uri=True, timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=FULL")
    check(
        state(c, "input") == load(ROOT / "source.json")["input"]
        and c.execute("select count(*) from jobs").fetchone() == (41486,),
        "scope",
    )
    lifecycle.scope(c)
    with c:
        put(c, "heartbeat", now())
    lifecycle.audit(c, (ROOT / "life133/accepted.sha256").read_text().strip())
    if not canary:
        check((ROOT / "accepted").read_text().strip() == state(c, "input"), "canary gate")
    with c:
        # flock guarantees any previous queue owner has exited.
        c.execute("update jobs set state='queued',reason='resume',next=0 where state='running'")
        c.execute(
            "update jobs set reason='verified_prior' where origin='reuse' and reason='unverified_prior'"
        )
    with BatchEvents(ROOT, "wiki", "global") as events:
        consume(c, ROOT, canary, events)


def consume(c, ROOT, canary, events):
    processed = 0
    while True:
        t = now()
        with c:
            put(c, "heartbeat", t)
        if int(state(c, "pause")) > t or not load_ok():
            if canary:
                print("deferred", flush=True)
                return
            with c:
                put(c, "mode", "backoff")
            time.sleep(20)
            continue
        job = c.execute(
            "select qid,attempts from jobs where qid in (select qid from life133_ready where next<=? order by seq limit 1)",
            (t,),
        ).fetchone()
        if job is None:
            if not c.execute("select 1 from jobs where state='queued' limit 1").fetchone():
                with c:
                    put(c, "mode", "complete")
                return
            time.sleep(20)
            continue
        q, tries = job
        events.beat(1, c.execute("select count(*) from life133_ready").fetchone()[0] - 1)
        a = json.loads(c.execute("select body from inputs where qid=?", (q,)).fetchone()[0])
        check(a["qid"] == q and a["links"] and not a["prior"], "scope")
        with c:
            c.execute(
                "update jobs set state='running',origin='full',at=?,reason='',attempts=attempts+1 where qid=?",
                (t, q),
            )
            put(c, "mode", "running")
        n = delay = 0
        reason = ""
        try:
            n = extract(c, a, ROOT)
            status = "value" if n else "empty"
        except Hold as exc:
            reason = str(exc)
            status = "no_page" if reason == "no_current_site" else "held"
        except MissingPage:
            status, reason = "no_page", "missing_page_404"
        except Cool as exc:
            status, reason, delay = "queued", "capacity", int(exc.args[0])
        except RateLimited as exc:
            status, reason, delay = "queued", "wiki_429", max(60, int(exc.retry_after) + 1)
        except SettlementPending:
            with c:
                c.execute(
                    "update jobs set state='queued',reason='awaiting_settlement',attempts=?,next=? where qid=?",
                    (tries, now() + 60, q),
                )
            events.beat(0, c.execute("select count(*) from life133_ready").fetchone()[0])
            if canary:
                return
            continue
        except Paid as exc:
            status, reason, delay = "failed", str(exc), 180
        except Exception as exc:
            status, reason = "failed", type(exc).__name__
            print(
                "isolation",
                q,
                reason,
                [(x.name, x.lineno) for x in traceback.extract_tb(exc.__traceback__)[-5:]],
                flush=True,
            )
            if (
                not c.execute("select 1 from calls where qid=?", (q,)).fetchone()
                and isinstance(exc, (AdapterError, OSError))
                and tries < 2
            ):
                status = "queued"
                delay = 60 * (2**tries)
            else:
                delay = 30
        t = now()
        with c:
            c.execute(
                "update jobs set state=?,reason=?,fields=?,at=?,next=? where qid=?",
                (status, reason, n, t, t + delay, q),
            )
            c.execute("insert into events values(?,?,?,?)", (q, t, status, reason))
            failures = int(state(c, "failures")) + 1 if status == "failed" else 0
            put(c, "failures", failures)
            put(c, "mode", "backoff" if delay else "queued")
            put(c, "heartbeat", t)
        if delay:
            set_pause(c, max(delay, min(3600, 30 * 2 ** min(failures, 7))))
        if status != "queued":
            events.emit("task", f"{q}:{tries}", ok=status in ("value", "empty"))
            if n:
                events.emit("output", q, action="added", count=n)
        events.beat(0, c.execute("select count(*) from life133_ready").fetchone()[0])
        print(q, status, n, reason, flush=True)
        if canary:
            return
        processed += 1
        time.sleep(45 if processed % 20 == 0 else 4)


if __name__ == "__main__":
    start()
