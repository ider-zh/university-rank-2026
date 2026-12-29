import { createHash, randomUUID } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { titleDedupeKey } from './aggregate.mjs';

const DAY_MS = 86400_000;

export function dayKey(now = Date.now()) {
  return new Date(now).toISOString().slice(0, 10);
}

function utcDayStart(now) {
  return Date.parse(new Date(now).toISOString().slice(0, 10) + 'T00:00:00.000Z');
}

function spreadFor(qid, spreadMs = DAY_MS) {
  const hash = createHash('sha256').update(qid).digest().readUInt32BE(0);
  return hash % spreadMs;
}

export function aggregateDedupeKey(item) {
  const url = String(item?.url || '');
  if (url.includes('://news.google.com/')) {
    return `title-day:${item.publishedAt?.slice(0, 10)}:${titleDedupeKey(item.title, item.source)}`;
  }
  return `url:${url.replace(/\/$/, '')}`;
}

/**
 * Persistent scheduler/checkpoint state for aggregate collection.
 * The database is separate from the public news database; pending rows still
 * enter the existing review store through backend/api/news/store.mjs.
 */
export function openAggregateStore(path = process.env.NEWS_AGGREGATE_DB || process.env.NEWS_STATE_DB || ':memory:') {
  const db = new DatabaseSync(path);
  db.exec(`
    PRAGMA busy_timeout=5000;
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS aggregate_schedule (
      qid TEXT PRIMARY KEY,
      due_at INTEGER NOT NULL,
      lease_until INTEGER NOT NULL DEFAULT 0,
      lease_token TEXT,
      failures INTEGER NOT NULL DEFAULT 0,
      backoff_until INTEGER NOT NULL DEFAULT 0,
      run_count INTEGER NOT NULL DEFAULT 0,
      accepted_total INTEGER NOT NULL DEFAULT 0,
      duplicate_total INTEGER NOT NULL DEFAULT 0,
      last_run_at INTEGER,
      last_success_at INTEGER,
      last_status TEXT,
      last_day TEXT
    );
    CREATE INDEX IF NOT EXISTS aggregate_due ON aggregate_schedule(due_at,backoff_until,lease_until);
    CREATE TABLE IF NOT EXISTS aggregate_runs (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      day TEXT NOT NULL, qid TEXT NOT NULL, started_at INTEGER NOT NULL, finished_at INTEGER,
      status TEXT NOT NULL, fetched INTEGER NOT NULL DEFAULT 0, accepted INTEGER NOT NULL DEFAULT 0,
      duplicates INTEGER NOT NULL DEFAULT 0, candidates INTEGER NOT NULL DEFAULT 0,
      google INTEGER NOT NULL DEFAULT 0, gdelt INTEGER NOT NULL DEFAULT 0,
      official INTEGER NOT NULL DEFAULT 0, error_code TEXT
    );
    CREATE INDEX IF NOT EXISTS aggregate_runs_day ON aggregate_runs(day,id);
    CREATE INDEX IF NOT EXISTS aggregate_runs_qid ON aggregate_runs(qid,started_at);
    CREATE TABLE IF NOT EXISTS aggregate_seen (
      qid TEXT NOT NULL, dedupe_key TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
      first_seen_at INTEGER NOT NULL, PRIMARY KEY(qid,dedupe_key)
    );
    CREATE TABLE IF NOT EXISTS aggregate_candidates (
      qid TEXT NOT NULL, url TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL,
      label TEXT, from_url TEXT, status TEXT NOT NULL, evidence TEXT,
      first_seen_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL,
      PRIMARY KEY(qid,url)
    );
    CREATE INDEX IF NOT EXISTS aggregate_candidates_status ON aggregate_candidates(status,qid);
  `);

  const insertSchedule = db.prepare(`INSERT OR IGNORE INTO aggregate_schedule(qid,due_at) VALUES(?,?)`);
  const getSchedule = db.prepare('SELECT * FROM aggregate_schedule WHERE qid=?');
  const claimDue = db.prepare(`SELECT qid FROM aggregate_schedule
    WHERE due_at<=? AND backoff_until<=? AND lease_until<?
    ORDER BY due_at,qid LIMIT ?`);
  const claimOne = db.prepare(`UPDATE aggregate_schedule
    SET lease_until=?, lease_token=?
    WHERE qid=? AND lease_until<? AND due_at<=? AND backoff_until<=?`);
  const finishSuccess = db.prepare(`UPDATE aggregate_schedule SET
    lease_until=0, lease_token=NULL, failures=0, backoff_until=0, run_count=run_count+1,
    accepted_total=accepted_total+?, duplicate_total=duplicate_total+?,
    last_run_at=?, last_success_at=?, last_status='ok', last_day=? WHERE qid=? AND lease_token=?`);
  const finishFailure = db.prepare(`UPDATE aggregate_schedule SET
    lease_until=0, lease_token=NULL, failures=failures+1, backoff_until=?, run_count=run_count+1,
    last_run_at=?, last_status=?, last_day=? WHERE qid=? AND lease_token=?`);
  const startRun = db.prepare(`INSERT INTO aggregate_runs
    (day,qid,started_at,status) VALUES(?,?,?,'running')`);
  const finishRun = db.prepare(`UPDATE aggregate_runs SET finished_at=?,status=?,fetched=?,accepted=?,
    duplicates=?,candidates=?,google=?,gdelt=?,official=?,error_code=? WHERE id=?`);
  const seenGet = db.prepare('SELECT 1 FROM aggregate_seen WHERE qid=? AND dedupe_key=?');
  const seenInsert = db.prepare(`INSERT OR IGNORE INTO aggregate_seen
    (qid,dedupe_key,url,title,first_seen_at) VALUES(?,?,?,?,?)`);
  const candidateUpsert = db.prepare(`INSERT INTO aggregate_candidates
    (qid,url,kind,source,label,from_url,status,evidence,first_seen_at,last_seen_at)
    VALUES(?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(qid,url) DO UPDATE SET label=excluded.label, from_url=excluded.from_url,
      evidence=excluded.evidence,last_seen_at=excluded.last_seen_at`);

  function transaction(fn) {
    db.exec('BEGIN IMMEDIATE');
    try {
      const result = fn();
      db.exec('COMMIT');
      return result;
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  }

  return {
    close: () => db.close(),
    dayKey,
    ensureSchedule(ids, now = Date.now(), spreadMs = DAY_MS) {
      const start = utcDayStart(now);
      transaction(() => {
        for (const qid of ids) {
          const existing = getSchedule.get(qid);
          if (!existing) insertSchedule.run(qid, start + spreadFor(qid, spreadMs));
        }
      });
      return ids.length;
    },
    claim(now = Date.now(), { limit = 10, leaseMs = 10 * 60000 } = {}) {
      return transaction(() => {
        const qids = claimDue.all(now, now, now, limit).map(r => r.qid);
        const claimed = [];
        for (const qid of qids) {
          const token = randomUUID();
          const result = claimOne.run(now + leaseMs, token, qid, now, now, now);
          if (result.changes) claimed.push({ qid, token });
        }
        return claimed;
      });
    },
    startRun(qid, now = Date.now(), day = dayKey(now)) {
      return Number(startRun.run(day, qid, now).lastInsertRowid);
    },
    completeRun(runId, fields = {}) {
      finishRun.run(
        fields.finishedAt ?? Date.now(), fields.status || 'ok', fields.fetched ?? 0,
        fields.accepted ?? 0, fields.duplicates ?? 0, fields.candidates ?? 0,
        fields.google ?? 0, fields.gdelt ?? 0, fields.official ?? 0, fields.errorCode ?? null,
        runId,
      );
    },
    succeed(qid, token, { now = Date.now(), accepted = 0, duplicates = 0 } = {}) {
      const nextDay = utcDayStart(now + DAY_MS) + spreadFor(qid);
      return !!finishSuccess.run(accepted, duplicates, now, now, dayKey(now), qid, token).changes;
    },
    fail(qid, token, { now = Date.now(), retryAfterMs = 0, errorCode = 'failed' } = {}) {
      const row = getSchedule.get(qid);
      const failures = (row?.failures || 0) + 1;
      const backoff = Math.max(retryAfterMs, Math.min(DAY_MS, 60000 * 2 ** Math.min(failures, 8)));
      const due = now + backoff;
      finishFailure.run(due, now, errorCode.slice(0, 64), dayKey(now), qid, token);
      return due;
    },
    filterNew(qid, items) {
      return items.filter(item => !seenGet.get(qid, aggregateDedupeKey(item)));
    },
    remember(qid, items, now = Date.now()) {
      transaction(() => {
        for (const item of items) {
          seenInsert.run(qid, aggregateDedupeKey(item), item.url, item.title.slice(0, 1024), now);
        }
      });
      return items.length;
    },
    rememberCandidates(qid, candidates, now = Date.now()) {
      transaction(() => {
        for (const candidate of candidates) {
          candidateUpsert.run(
            qid, candidate.url, candidate.kind || 'list', candidate.source || 'aggregate',
            candidate.label || null, candidate.from || null, candidate.status || 'unverified',
            candidate.evidence ? JSON.stringify(candidate.evidence).slice(0, 10000) : null, now, now,
          );
        }
      });
      return candidates.length;
    },
    metrics(day = dayKey()) {
      const runs = db.prepare(`SELECT
        count(*) AS started,
        sum(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS succeeded,
        sum(CASE WHEN status='failed' THEN 1 ELSE 0 END) AS failed,
        sum(fetched) AS fetched, sum(accepted) AS accepted, sum(duplicates) AS duplicates,
        sum(candidates) AS candidates, sum(google) AS google, sum(gdelt) AS gdelt,
        sum(official) AS official
        FROM aggregate_runs WHERE day=?`).get(day);
      const schedule = db.prepare(`SELECT
        count(*) AS total,
        sum(CASE WHEN last_day=? AND last_status='ok' THEN 1 ELSE 0 END) AS completedToday,
        sum(CASE WHEN lease_until>? THEN 1 ELSE 0 END) AS inFlight,
        sum(CASE WHEN backoff_until>? THEN 1 ELSE 0 END) AS backingOff,
        sum(CASE WHEN due_at<=? AND lease_until<=? AND backoff_until<=? THEN 1 ELSE 0 END) AS due
        FROM aggregate_schedule`).get(day, Date.now(), Date.now(), Date.now(), Date.now(), Date.now());
      const candidates = db.prepare(`SELECT status,count(*) AS total
        FROM aggregate_candidates GROUP BY status`).all();
      return {
        schemaVersion: 1, day, runs, schedule,
        candidates: Object.fromEntries(candidates.map(r => [r.status, r.total])),
      };
    },
  };
}
