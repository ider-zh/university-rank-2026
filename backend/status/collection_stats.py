"""Read-only news collection samplers.

This module reads the pilot database and optional live publication receipts. Daily rollups are
persisted by collect.py in the status history database because candidate rows
can later change from quarantine/duplicate into pending.  No article URL, QID
or raw upstream error is published by the serve projection.
"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
import re
from pathlib import Path
import sqlite3

BEIJING = timezone(timedelta(hours=8))
DAY_SECONDS = 86400
GAP_SECONDS = 30
HISTORY_DAYS = 90

PROVIDERS = {
    "googleNews": {
        "query": ("google-rss", "google"),
        "candidate": ("google-rss", "google"),
        "host": "news.google.com",
        "compare": True,
    },
    "gdelt": {
        "query": ("gdelt",),
        "candidate": ("gdelt",),
        "host": "api.gdeltproject.org",
        "compare": False,
    },
}

DAY_METRICS = (
    "requests", "covered", "withResults", "success", "failed", "raw", "parsed",
    "matched", "pending", "published", "duplicates", "quarantine",
    "pendingAdded", "publishedAdded",
)


def beijing_day(now):
    return datetime.fromtimestamp(int(now), BEIJING).date().isoformat()


def day_start(day):
    return int(datetime.fromisoformat(day).replace(tzinfo=BEIJING).timestamp())


def day_of_timestamp(value, milliseconds=False):
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    value = float(value)
    if milliseconds or value > 10**12:
        value /= 1000.0
    return datetime.fromtimestamp(value, BEIJING).date().isoformat()


def missing(now):
    return {"at": int(now), "day": beijing_day(now), "state": "missing"}


def _connect(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    db.execute("PRAGMA query_only=ON")
    db.execute("BEGIN")
    return closing(db)


def _tables(db):
    return {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view')")}


def _columns(db, table):
    try:
        return {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}
    except sqlite3.Error:
        return set()


def _placeholders(values):
    return ",".join("?" for _ in values)


def _int(value):
    return int(value) if isinstance(value, (int, float)) and value >= 0 else None


def _max_time_ms_to_seconds(value):
    value = _int(value)
    if value is None:
        return None
    return value // 1000 if value > 10**12 else value


def normalize_reason(outcome=None, http=None, reason=None):
    text = " ".join(str(x or "") for x in (outcome, reason)).lower()
    code = str(reason or outcome or "").lower()
    if http == 429 or http == 503 or "rate-limit" in text or "too many requests" in text or "429" in text:
        return "rate-limit"
    if http in (401, 403) or "robots" in text or "denied" in text or "forbidden" in text or "access-challenge" in text:
        return "denied"
    if any(x in text for x in ("timeout", "timed out", "network", "econn", "unreachable", "dns", "connection")):
        return "network"
    if any(x in text for x in ("invalid", "query-error", "http-400", "bad request", "empty-object", "missing-articles")):
        return "invalid"
    if any(x in text for x in ("metadata", "title-or-date", "canonical", "publisher-mismatch", "article-metadata")):
        return "metadata"
    if any(x in text for x in ("unresolved", "redirect", "unverified-origin", "unsafe", "origin")):
        return "unresolved"
    if code == "empty-list":
        return "empty"
    if code in ("articles","ok") and http == 200:
        return "ok"
    return "other"


def roster_labels(home=None):
    path = Path(home or os.environ.get(
        "NEWS_AGGREGATE_ROOT", Path.home() / ".local/share/unirank-news-aggregate")) / "published.json"
    labels = {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for school in data.get("universities", []):
            qid = school.get("id")
            names = school.get("names") or {}
            if isinstance(qid, str) and qid.startswith("Q"):
                labels[qid] = [names.get("zh"), names.get("en"), None]
    except (OSError, ValueError, AttributeError):
        return {}
    return labels


def _roster_total(db, home):
    """Only the ordered roster already accepted by the dispatcher may set limits."""
    data = json.loads((Path(home)/"published.json").read_bytes())
    ids = [school["id"] for school in data["universities"]]
    if not ids or len(set(ids)) != len(ids) or data.get("topCount") != len(ids) or not all(
            isinstance(q,str) and re.fullmatch("Q[1-9][0-9]*",q) for q in ids):
        raise ValueError("Invalid roster")
    if db.execute("SELECT release FROM schedule").fetchone() != (data.get("release"),):
        raise ValueError("Release mismatch")
    for table in ("rss_rotation","rotation"):
        if {q for q, in db.execute(f"SELECT qid FROM {table}")} != set(ids):
            raise ValueError("Roster differs from active queue")
    return len(ids)


def request_budget(db, day, home):
    total = _roster_total(db, home)
    counts = dict(db.execute("SELECT kind,count(*) FROM requests WHERE day=? GROUP BY kind", (day,)))
    # Charge every row, even if an older transport used a different kind.
    return {
        "totalSchools": total, "limit": 2 * total, "used": sum(counts.values()),
        "byKind": {kind: counts.get(kind, 0) for kind in ("query", "robots", "index", "original")},
        "budgetResetAt": day_start(day) + DAY_SECONDS,
    }


def _query_diagnostics(db, day, providers):
    """Return request-level query rows. Diagnostics are optional by schema."""
    if "requests" not in _tables(db):
        return []
    cols = _columns(db, "diagnostics")
    diag_join = ""
    select_extra = "NULL AS http,NULL AS outcome,NULL AS raw,NULL AS parsed,NULL AS finished_ms,NULL AS retry_ms"
    if cols:
        diag_join = " LEFT JOIN diagnostics d ON d.request_id=r.rowid"
        select_extra = "d.http,d.outcome,d.raw,d.parsed,d.finished_ms,d.retry_ms"
    sql = f"""
      SELECT r.qid,r.at,r.provider,{select_extra}
      FROM requests r{diag_join}
      WHERE r.day=? AND r.kind='query'
        AND r.provider IN ({_placeholders(providers)})
      ORDER BY r.rowid
    """
    return [dict(qid=qid, at=at, provider=provider, http=http, outcome=outcome,
                  raw=raw, parsed=parsed, finished_ms=finished, retry_ms=retry)
            for qid, at, provider, http, outcome, raw, parsed, finished, retry
            in db.execute(sql, (day, *providers))]


def _candidate_counts(db, day, providers, by_at_day=False):
    if "candidates" not in _tables(db):
        return {}
    if by_at_day:
        at_expr = """CASE WHEN typeof(at)='integer' AND at>100000000000 THEN at/1000
                          ELSE at END"""
        where = f"""date({at_expr}+28800,'unixepoch')=? AND result='added'
                    AND reason='pending'"""
        group = "qid"
        sql = f"""SELECT qid,count(*) FROM candidates
                  WHERE provider IN ({_placeholders(providers)}) AND {where}
                  GROUP BY qid"""
    else:
        where = "day=?"
        group = "qid,result,reason"
        sql = f"""SELECT qid,result,reason,count(*) FROM candidates
                  WHERE day=? AND provider IN ({_placeholders(providers)})
                  GROUP BY qid,result,reason"""
    out = {}
    for row in db.execute(sql, (day, *providers) if not by_at_day else
                         (*providers, day)):
        if by_at_day:
            out[row[0]] = {"pendingAdded": row[1]}
        else:
            qid, result, reason, n = row
            item = out.setdefault(qid, {})
            if result == "duplicate":
                item["duplicates"] = item.get("duplicates", 0) + n
            elif result == "quarantine":
                item["quarantine"] = item.get("quarantine", 0) + n
            elif result == "added" and reason == "pending":
                item["pending"] = item.get("pending", 0) + n
    return out


def _matched_count(db, day):
    if "original_matches" not in _tables(db):
        return None
    cols = _columns(db, "original_matches")
    if "reason" not in cols or "url" not in cols:
        return None
    return db.execute("""SELECT count(DISTINCT url) FROM original_matches
                         WHERE day=? AND reason='matched'""", (day,)).fetchone()[0]


def _daily_rows(db, providers, source):
    days = {}
    if "requests" in _tables(db):
        diag = "diagnostics" in _tables(db)
        join = " LEFT JOIN diagnostics d ON d.request_id=r.rowid" if diag else ""
        raw = "coalesce(sum(d.raw),0)" if diag else "0"
        parsed = "coalesce(sum(d.parsed),0)" if diag else "0"
        with_results = "count(DISTINCT CASE WHEN d.parsed>0 THEN r.qid END)" if diag else "0"
        success = """sum(CASE WHEN d.http BETWEEN 200 AND 299
            AND d.outcome IN ('articles','empty-list') THEN 1 ELSE 0 END)""" if diag else "0"
        failed = f"""sum(CASE WHEN d.finished_ms IS NULL THEN 0
            WHEN d.http BETWEEN 200 AND 299 AND d.outcome IN ('articles','empty-list')
            THEN 0 ELSE 1 END)""" if diag else "0"
        sql = f"""SELECT r.day,count(*),count(DISTINCT r.qid),{with_results},
                         {success},{failed},{raw},{parsed}
                  FROM requests r{join}
                  WHERE r.kind='query' AND r.provider IN ({_placeholders(providers)})
                  GROUP BY r.day"""
        for day, requests, covered, withres, ok, bad, raws, pars in db.execute(sql, providers):
            days[day] = {
                "day": day, "requests": requests or 0, "covered": covered or 0,
                "withResults": withres or 0, "success": ok or 0, "failed": bad or 0,
                "raw": raws or 0, "parsed": pars or 0, "matched": None,
                "pending": 0, "published": None, "duplicates": 0, "quarantine": 0,
                "pendingAdded": 0, "publishedAdded": None,
            }
            if not diag:
                days[day].update(dict.fromkeys(("withResults", "success", "failed", "raw", "parsed")))
    if "candidates" in _tables(db):
        for day, duplicates, quarantine in db.execute(f"""
            SELECT day,
              sum(CASE WHEN result='duplicate' THEN 1 ELSE 0 END),
              sum(CASE WHEN result='quarantine' THEN 1 ELSE 0 END)
            FROM candidates WHERE provider IN ({_placeholders(providers)})
            GROUP BY day""", providers):
            row = days.setdefault(day, {"day": day})
            row["duplicates"] = duplicates or 0
            row["quarantine"] = quarantine or 0
        at_expr = """CASE WHEN typeof(at)='integer' AND at>100000000000 THEN at/1000
                          ELSE at END"""
        for day, pending in db.execute(f"""
            SELECT date({at_expr}+28800,'unixepoch') d,count(*)
            FROM candidates
            WHERE provider IN ({_placeholders(providers)}) AND result='added'
              AND reason='pending' AND at IS NOT NULL
            GROUP BY d""", providers):
            if day:
                row = days.setdefault(day, {"day": day})
                row["pendingAdded"] = pending or 0
                row["pending"] = pending or 0
    if source == "googleNews" and "original_matches" in _tables(db):
        for day, matched in db.execute("""SELECT day,count(DISTINCT url)
            FROM original_matches WHERE reason='matched' GROUP BY day"""):
            days.setdefault(day, {"day": day})["matched"] = matched or 0
    # Ensure all documented keys exist even when a table was absent.
    for row in days.values():
        for key in DAY_METRICS:
            if key not in row:
                row[key] = None if key in ("matched", "published", "publishedAdded") else 0
    return [days[d] for d in sorted(days)]


def _compare(db, day):
    if "gnews_runs" not in _tables(db):
        return None
    result = {"runs": 0, "failed": 0, "entries": 0, "eligible": 0, "shared": 0,
              "onlyPython": 0, "onlyNode": 0, "opaque": 0, "schoolLinks": 0,
              "sharedPending": 0}
    metric_keys = ("entries", "eligible", "shared", "onlyPython", "onlyNode",
                   "opaque", "schoolLinks")
    for status, metrics in db.execute(
            "SELECT status,metrics FROM gnews_runs WHERE day=?", (day,)):
        result["runs"] += 1
        if status != "ok":
            result["failed"] += 1
        try:
            data = json.loads(metrics or "{}")
        except ValueError:
            data = {}
        for key in metric_keys:
            value = data.get(key)
            if isinstance(value, int) and value >= 0:
                result[key] += value
    if {"gnews_overlap", "candidates"} <= _tables(db):
        try:
            result["sharedPending"] = db.execute("""
                SELECT count(*) FROM gnews_overlap o
                JOIN candidates c USING(day,qid,n)
                WHERE c.provider='google-rss' AND o.day=? AND c.result='added' AND c.reason='pending'
            """, (day,)).fetchone()[0]
        except sqlite3.Error:
            pass
    return result


def _school_rows(db, day, providers, query_rows, candidate_map, labels):
    by_qid = {}
    for row in query_rows:
        qid = row["qid"]
        if not qid:
            continue
        item = by_qid.setdefault(qid, {
            "qid": qid, "requests": 0, "parsed": 0, "pending": 0,
            "duplicates": 0, "quarantine": 0, "lastAt": None,
            "http": None, "reason": None, "_sortAt": 0})
        item["requests"] += 1
        if isinstance(row["parsed"], int):
            item["parsed"] += max(row["parsed"], 0)
        at = _max_time_ms_to_seconds(row["finished_ms"] or row["at"]) or 0
        if at >= item["_sortAt"]:
            item["_sortAt"] = at
            item["lastAt"] = at or None
            item["http"] = row["http"] if isinstance(row["http"], int) else None
            item["reason"] = normalize_reason(row["outcome"], row["http"])
    for qid, counts in candidate_map.items():
        item = by_qid.setdefault(qid, {
            "qid": qid, "requests": 0, "parsed": 0, "pending": 0,
            "duplicates": 0, "quarantine": 0, "lastAt": None,
            "http": None, "reason": None, "_sortAt": 0})
        for key in ("pending", "duplicates", "quarantine"):
            item[key] = counts.get(key, 0)
    rows = sorted(by_qid.values(), key=lambda x: x["_sortAt"], reverse=True)[:200]
    out = []
    for item in rows:
        item.pop("_sortAt", None)
        # The private snapshot keeps only the stable QID.  The public serve
        # projection replaces it with a trusted display name and strips QID.
        out.append(item)
    return out


def _anomalies(db, day, query_rows):
    rows = []
    for row in query_rows:
        if not row["finished_ms"]:
            continue
        reason = normalize_reason(row["outcome"], row["http"])
        if reason in ("ok", "empty"):
            continue
        at = _max_time_ms_to_seconds(row["finished_ms"] or row["at"])
        rows.append({"qid": row["qid"], "at": at, "http": row["http"], "reason": reason})
    # Rules, index and original-page failures must remain visible even when
    # all RSS searches succeeded. They never enter the query denominator.
    if "diagnostics" in _tables(db):
        providers = {r["provider"] for r in query_rows}
        for provider in providers:
            for qid,at,http,outcome in db.execute("""
                SELECT r.qid,d.finished_ms,d.http,d.outcome FROM requests r
                JOIN diagnostics d ON d.request_id=r.rowid
                WHERE r.provider=? AND r.day=? AND r.kind!='query'
                  AND d.outcome!='ok' ORDER BY d.finished_ms DESC LIMIT 20
            """, (provider,day)):
                rows.append(dict(qid=qid,at=_max_time_ms_to_seconds(at),http=http,
                                 reason=normalize_reason(outcome,http)))
    rows.sort(key=lambda x: x["at"] or 0, reverse=True)
    return rows[:20]


def _cycle_covered(db, source, total):
    table = "rss_rotation" if source=="googleNews" else "rotation"
    first = db.execute(f"SELECT min(turn) FROM {table}").fetchone()[0]
    cycle = first//total + 1
    remaining = db.execute(f"SELECT count(*) FROM {table} WHERE turn<?",(cycle*total,)).fetchone()[0]
    return total-remaining, cycle


def _pending_and_queue(db, now):
    pending = queue = None
    if "news" in _tables(db) and "status" in _columns(db, "news"):
        pending = db.execute("SELECT count(*) FROM news WHERE status='pending'").fetchone()[0]
    if "original_queue" in _tables(db):
        cols = _columns(db, "original_queue")
        try:
            if "expires" in cols:
                queue = db.execute(
                    "SELECT count(DISTINCT url) FROM original_queue WHERE expires>?",
                    (now * 1000,)).fetchone()[0]
            else:
                queue = db.execute("SELECT count(DISTINCT url) FROM original_queue").fetchone()[0]
        except sqlite3.Error:
            queue = None
    return pending, queue


def _next_run(db, source, now, budget):
    # The next global wake and the earliest source eligibility are different.
    row = db.execute("SELECT provider,due,busy FROM dispatcher WHERE id=1").fetchone()
    wake = _max_time_ms_to_seconds(row[1]) if row and not row[2] and row[1] else None
    last = db.execute("SELECT max(at) FROM hosts").fetchone()[0]
    due = [wake or 0, (_max_time_ms_to_seconds(last) or 0) + GAP_SECONDS]
    if source=="gdelt":
        at = db.execute("SELECT at FROM hosts WHERE host=?", (PROVIDERS[source]["host"],)).fetchone()
        if at:
            due.append(_max_time_ms_to_seconds(at[0])+90)
    if budget["used"] >= budget["limit"]:
        wake = max(wake or 0,budget["budgetResetAt"])
        due.append(wake)
    return (max(due) if max(due)>now else None),wake


def publication_days(db, now, path):
    """Join actual commits to frozen review evidence. Never infer a historical zero."""
    if not path or "aggregate_evidence" not in _tables(db):
        return {}
    try:
        db.execute("ATTACH DATABASE ? AS formal", (Path(path).resolve().as_uri()+"?mode=ro",))
        db.execute("SELECT qid,url,title,publishedAt,source,language,sourceType,status FROM formal.news LIMIT 0")
        db.execute("SELECT qid,updatedAt FROM formal.refresh LIMIT 0")
        since, = db.execute("SELECT since FROM formal.aggregate_coverage WHERE id=1").fetchone()
        if type(since) is not int or not 0 < since <= now:
            return {}
        start = day_start(beijing_day(now)) - (HISTORY_DAYS-1)*DAY_SECONDS
        # A mid-day migration doesn't cover the first partial calendar day.
        days = {beijing_day(t): 0 for t in range(start, now+1, DAY_SECONDS) if t >= since}
        result = {source: days.copy() for source in PROVIDERS}
        rows = db.execute("""
          SELECT p.channel,p.release_day,count(DISTINCT p.news_key),
            min(EXISTS(SELECT 1 FROM main.aggregate_evidence e
              WHERE e.news_key=p.news_key AND e.channel=p.channel
                AND e.fingerprint=p.fingerprint AND e.reviewed_at=p.reviewed_at)
              AND EXISTS(SELECT 1 FROM main.aggregate_evidence a
                WHERE a.news_key=p.news_key AND a.owner=1))
          FROM formal.aggregate_publications p
          WHERE p.released_at BETWEEN ? AND ?
          GROUP BY p.channel,p.release_day""", (start, now))
        for channel, day, count, complete in rows:
            if day in days:
                result[channel][day] = count if complete else None
        # A surviving receipt also proves when its other verified channels
        # should have been recorded. Missing siblings invalidate those zeros.
        for channel, day in db.execute("""
          SELECT DISTINCT e.channel,p.release_day
          FROM formal.aggregate_publications p JOIN main.aggregate_evidence e
            ON e.news_key=p.news_key AND e.fingerprint=p.fingerprint
            AND e.reviewed_at=p.reviewed_at AND e.channel<>p.channel
          WHERE p.released_at BETWEEN ? AND ? AND NOT EXISTS (
            SELECT 1 FROM formal.aggregate_publications other
            WHERE other.news_key=p.news_key AND other.channel=e.channel
              AND other.released_at=p.released_at)""", (start, now)):
            if day in days:
                result[channel][day] = None
        return result
    except (sqlite3.Error, OSError, TypeError, ValueError, KeyError):
        # The optional evidence store must not interrupt collection diagnostics.
        return {}


def build_collection(db, source, day, now, budget, labels, home, publications=None):
    cfg = PROVIDERS[source]
    providers = cfg["query"]
    total = budget["totalSchools"]
    query_rows = _query_diagnostics(db, day, providers)
    candidate_map = _candidate_counts(db, day, providers)
    pending_by_at = _candidate_counts(db, day, providers, by_at_day=True)
    matched = _matched_count(db, day) if source == "googleNews" else 0
    pending_total, queue = _pending_and_queue(db, now)
    pending_stock = pending_total
    if source=="gdelt":
        queue = None
    if pending_total is not None:
        # Every admission has one provider. If reviews later reduce the stock,
        # never attribute the total across providers by summing historical events.
        owners = dict(db.execute("""SELECT provider,count(*) FROM candidates
            WHERE result='added' AND reason='pending' GROUP BY provider"""))
        owned = sum(owners.get(p,0) for p in providers)
        if owned == sum(owners.values()):
            pending_total = min(pending_total,owned)
        elif pending_total == sum(owners.values()) or not owned:
            pending_total = owned
        else:
            pending_total = None
        if {"aggregate_items","aggregate_links"} <= _tables(db):
            pending = dict(db.execute("""SELECT l.provider,count(*) FROM aggregate_links l
                JOIN aggregate_items i USING(news_key,qid) JOIN news n USING(qid,url)
                WHERE l.owner=1 AND n.status='pending' GROUP BY l.provider"""))
            if sum(pending.values()) == pending_stock:
                pending_total = sum(pending.get(p,0) for p in providers)

    requests_n = len(query_rows)
    covered = len({r["qid"] for r in query_rows if r["qid"]})
    with_results = len({r["qid"] for r in query_rows
                        if isinstance(r.get("parsed"), (int,float)) and r["parsed"] > 0})
    success = sum(1 for r in query_rows if normalize_reason(r["outcome"], r["http"]) in ("ok", "empty"))
    failed = sum(r["finished_ms"] is not None for r in query_rows) - success
    raw = sum(r["raw"] for r in query_rows if isinstance(r.get("raw"), (int,float)))
    parsed = sum(r["parsed"] for r in query_rows if isinstance(r.get("parsed"), (int,float)))
    duplicates = sum(x.get("duplicates", 0) for x in candidate_map.values())
    quarantine = sum(x.get("quarantine", 0) for x in candidate_map.values())
    for counts in candidate_map.values():
        counts["pending"] = 0
    for qid,counts in pending_by_at.items():
        candidate_map.setdefault(qid,{})["pending"] = counts["pendingAdded"]
    pending_added = sum(x.get("pendingAdded", 0) for x in pending_by_at.values())

    diagnostics = "diagnostics" in _tables(db)
    details = "d.finished_ms,r.at,d.http" if diagnostics else "NULL,r.at,NULL"
    join = "LEFT JOIN diagnostics d ON d.request_id=r.rowid" if diagnostics else ""
    last_request = db.execute(f"""SELECT {details} FROM requests r
        {join} WHERE kind='query'
        AND provider IN ({_placeholders(providers)}) ORDER BY r.rowid DESC LIMIT 1""",providers).fetchone()
    last_at = _max_time_ms_to_seconds(last_request[0] or last_request[1]) if last_request else None
    last_http = _int(last_request[2]) if last_request else None
    backoff_until = None
    if "hosts" in _tables(db):
        value = db.execute("SELECT max(backoff) FROM hosts WHERE host=?",
                           (cfg["host"],)).fetchone()[0]
        backoff_until = _max_time_ms_to_seconds(value)
    if source == "gdelt" and "schedule" in _tables(db):
        value = db.execute("SELECT max(pause_until) FROM schedule").fetchone()[0]
        schedule_until = _max_time_ms_to_seconds(value)
        if schedule_until and (backoff_until is None or schedule_until > backoff_until):
            backoff_until = schedule_until

    next_run, wake = _next_run(db, source, now, budget)
    if backoff_until and backoff_until > now:
        next_run = max(next_run or 0,backoff_until)
    else:
        backoff_until = None
    busy = False
    if "dispatcher" in _tables(db) and {"busy", "provider"} <= _columns(db, "dispatcher"):
        row = db.execute("SELECT busy,provider FROM dispatcher WHERE id=1").fetchone()
        busy = bool(row and row[0] and (row[1] in providers or (source=="googleNews" and row[1] in ("original","index"))))

    if budget["used"] >= budget["limit"]:
        state = "budget"
    elif backoff_until and backoff_until > now:
        state = "backoff"
    elif busy:
        state = "running"
    elif next_run and next_run > now + 1:
        state = "waiting"
    elif last_at and now - last_at <= GAP_SECONDS + 30:
        state = "running"
    else:
        state = "idle"

    cycle_covered, cycle = _cycle_covered(db, source, total)
    schools = _school_rows(db, day, providers, query_rows, candidate_map, labels)
    if not diagnostics and requests_n:
        with_results = success = failed = raw = parsed = None
        for school in schools:
            if school["requests"]:
                school["parsed"] = None
    anomalies = _anomalies(db, day, query_rows)
    publications = publications or {}
    published = publications.get(day)
    daily = {r["day"]:r for r in _daily_rows(db, providers, source)}
    for date, count in publications.items():
        row = daily.setdefault(date, {"day":date, **dict.fromkeys(DAY_METRICS)})
        row["published"] = row["publishedAdded"] = count
    today_metrics = {
        "requests": requests_n, "covered": covered, "withResults": with_results,
        "success": success, "failed": failed, "raw": raw, "parsed": parsed,
        "matched": matched, "pending": pending_added, "published": published,
        "duplicates": duplicates, "quarantine": quarantine,
        "pendingAdded": pending_added, "publishedAdded": published,
    }
    # Replace the derived entry for today; pendingAdded uses event time above.
    daily[day] = {"day": day, **today_metrics}

    result = {
        "at": int(now), "day": day, "state": state,
        "lastAt": last_at, "nextAt": next_run, "backoffUntil": backoff_until,
        "lastHttp": last_http, "nextRunAt": wake,
        "totalSchools": total, "checkedToday": covered,
        "withResultsToday": with_results, "cycleCovered": cycle_covered,
        "cycleRemaining": max((total or 0) - cycle_covered, 0) if total else None,
        "cycle": cycle,
        "dailyLimit": None,  # Legacy channel limit is unused for both providers.
        "httpUsed": budget["used"], "httpLimit": budget["limit"],
        "gapSeconds": GAP_SECONDS, "intervalSeconds": GAP_SECONDS,
        "queue": queue, "pendingTotal": pending_total,
        "today": today_metrics, "publicationVersion": 1,
        "funnel": {
            "raw": raw, "parsed": parsed, "matched": matched,
            "pending": pending_added, "duplicates": duplicates,
            "quarantine": quarantine, "published": published,
        },
        "schools": schools, "anomalies": anomalies, "daily": [daily[d] for d in sorted(daily)],
    }
    if cfg["compare"]:
        result["compare"] = _compare(db, day)
    return result


def sample(now, home=None, labels=None, live=None):
    now = int(now)
    day = beijing_day(now)
    home = Path(home or os.environ.get(
        "NEWS_AGGREGATE_ROOT", Path.home() / ".local/share/unirank-news-aggregate"))
    path = home / "state" / "pilot.sqlite"
    result = {"at": now, "day": day}
    if not path.exists():
        for source in PROVIDERS:
            result[source] = missing(now)
        return result
    roster = roster_labels(home)
    if labels:
        # Discovery labels are trusted and may include a Japanese label later.
        for qid, names in labels.items():
            if isinstance(names, list) and len(names) >= 2:
                roster[qid] = [names[0], names[1], names[2] if len(names) > 2 else None]
    try:
        with _connect(path) as db:
            budget = request_budget(db, day, home)
            publications = publication_days(db, now, live or os.environ.get("NEWS_AGGREGATE_PUBLICATION_DB"))
            for source in PROVIDERS:
                try:
                    result[source] = build_collection(
                        db, source, day, now, budget, roster, home, publications.get(source))
                except sqlite3.Error:
                    result[source] = missing(now)
    except (sqlite3.Error, ValueError, OSError, KeyError, TypeError, AttributeError):
        for source in PROVIDERS:
            result.setdefault(source, missing(now))
    return result


def init_history(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collection_days(
        provider TEXT NOT NULL, day TEXT NOT NULL, metrics TEXT NOT NULL,
        updated_at INTEGER NOT NULL, PRIMARY KEY(provider,day))""")
    db.execute("CREATE INDEX IF NOT EXISTS collection_days_day ON collection_days(day)")


def save_history(db, now, collections):
    if not isinstance(collections, dict):
        return
    init_history(db)
    day = beijing_day(now)
    for provider in PROVIDERS:
        item = collections.get(provider)
        if not isinstance(item, dict) or item.get("state") in (None, "missing", "stale"):
            continue
        if item.get("day") != day or not isinstance(item.get("today"), dict):
            continue
        metrics = {k: item["today"].get(k) for k in DAY_METRICS}
        db.execute("""INSERT INTO collection_days(provider,day,metrics,updated_at)
                      VALUES(?,?,?,?)
                      ON CONFLICT(provider,day) DO UPDATE SET
                        metrics=excluded.metrics,updated_at=excluded.updated_at""",
                   (provider, day, json.dumps(metrics, separators=(",", ":")), int(now)))


def attach_history(db, now, collections):
    if not isinstance(collections, dict):
        return collections
    init_history(db)
    today = beijing_day(now)
    start_day = beijing_day(int(now) - (HISTORY_DAYS - 1) * DAY_SECONDS)
    for provider in PROVIDERS:
        item = collections.get(provider)
        if not isinstance(item, dict) or item.get("state") in ("missing", "stale"):
            continue
        derived = {row["day"]: row for row in item.pop("daily", [])
                   if isinstance(row, dict) and isinstance(row.get("day"), str)}
        saved = {}
        try:
            rows = db.execute("""SELECT day,metrics FROM collection_days
                                WHERE provider=? AND day>=? ORDER BY day""",
                              (provider, start_day)).fetchall()
        except sqlite3.Error:
            rows = []
        for day, payload in rows:
            try:
                metrics = json.loads(payload)
                if isinstance(metrics, dict):
                    saved[day] = {"day": day, **{k: metrics.get(k) for k in DAY_METRICS}}
            except ValueError:
                continue
        merged = {}
        for day, row in derived.items():
            if start_day <= day <= today:
                merged[day] = {k: row.get(k) for k in ("day", *DAY_METRICS)}
        for day, row in saved.items():
            # Cached counts cannot prove publication. Only the joined ledger can.
            if day != today:
                current = merged.setdefault(day, {"day":day, **dict.fromkeys(DAY_METRICS)})
                for key in DAY_METRICS:
                    if key not in ("published", "publishedAdded") and current[key] is None:
                        current[key] = row[key]
        history = [merged[d] for d in sorted(merged) if start_day <= d <= today]
        item["history"] = history
        item["windows"] = {str(n):[r for r in history
                                  if r["day"]>=beijing_day(now-(n-1)*DAY_SECONDS)]
                           for n in (7,30,90)}
    return collections
