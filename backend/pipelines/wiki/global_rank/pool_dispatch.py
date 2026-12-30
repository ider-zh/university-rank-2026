"""Claim due Wikipedia jobs without loading the extraction harness."""

import json
import sqlite3


ELIGIBLE = """state='queued' AND site=1
    AND EXISTS (SELECT 1 FROM university_seeds s WHERE s.qid=jobs.qid)
    AND NOT EXISTS (SELECT 1 FROM life133_block b WHERE b.qid=jobs.qid)"""
DUE = ELIGIBLE + " AND next<=?"


def pool_backlog(c):
    """Include delayed retries so the worker waits for them before declaring completion."""
    return c.execute("SELECT count(*) FROM jobs WHERE " + ELIGIBLE).fetchone()[0]


def next_pool_job(c, now_ts):
    return c.execute(f"SELECT qid,attempts FROM jobs WHERE {DUE} ORDER BY seq LIMIT 1",
                     (now_ts,)).fetchone()


def claim_pool_job(c, qid, now_ts):
    row = c.execute("SELECT body FROM inputs WHERE qid=?", (qid,)).fetchone()
    try:
        item = json.loads(row[0]) if row else None
    except (ValueError, TypeError, RecursionError):
        item = None
    if (isinstance(item, dict) and item.get("qid") == qid and item.get("links")
            and "prior" in item and not item["prior"]):
        try:
            changed = c.execute(f"""UPDATE jobs SET state='running',origin='full',at=?,reason='',
                                    attempts=attempts+1 WHERE qid=? AND {DUE}""", (now_ts, qid, now_ts))
            return item if changed.rowcount else None
        except sqlite3.IntegrityError:
            reason = "seed_pool_claim_hold"
    else:
        reason = "seed_pool_scope_hold"
    c.execute(f"UPDATE jobs SET state='held',reason=?,at=? WHERE qid=? AND {DUE}",
              (reason, now_ts, qid, now_ts))
    return None
