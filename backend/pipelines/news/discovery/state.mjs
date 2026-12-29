import { DatabaseSync } from 'node:sqlite';
import { gzipSync, gunzipSync } from 'node:zlib';
import { fingerprint } from '../translation-policy.mjs';
import { identity, release, schools } from './catalog.mjs';

export const latestRows = `SELECT d.qid,d.data FROM discovery d JOIN
  (SELECT qid,max(release) release FROM discovery WHERE release<=? GROUP BY qid) USING(qid,release)`;

export function currentRecord(qid, raw) {
  const data = JSON.parse(raw);
  if (schools.get(qid)?.website && (data.active || data.previous)) {
    const school = identity(qid);
    if (data.previous && !school?.owns(data.previous.url)) delete data.previous;
    if (data.active && !school?.owns(data.active.url)) {
      data.active = data.previous;
      delete data.previous;
    }
  }
  return data;
}

// Separate from the backend news/review database. No article text enters the model queue.
export function openState(path = process.env.NEWS_STATE_DB || ':memory:') {
  const db = new DatabaseSync(path);
  db.exec(`
    PRAGMA busy_timeout=5000;
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS discovery (
      release TEXT, qid TEXT, data TEXT NOT NULL, PRIMARY KEY (release,qid)
    );
    CREATE TABLE IF NOT EXISTS responses (
      url TEXT PRIMARY KEY, expires INTEGER, failures INTEGER, body BLOB, status INTEGER
    );
    CREATE TABLE IF NOT EXISTS hosts (host TEXT PRIMARY KEY, due INTEGER);
    CREATE INDEX IF NOT EXISTS by_school ON discovery(qid,release);
    CREATE TABLE IF NOT EXISTS discovery_events (
      id INTEGER PRIMARY KEY, qid TEXT NOT NULL, startedAt INTEGER NOT NULL, finishedAt INTEGER,
      status TEXT NOT NULL, phase TEXT NOT NULL, leaseUntil INTEGER, calls INTEGER NOT NULL DEFAULT 0,
      inputTokens INTEGER, outputTokens INTEGER
    );
    CREATE TABLE IF NOT EXISTS discovery_turns(event INTEGER PRIMARY KEY,qid TEXT,task TEXT,legacy TEXT);
    CREATE INDEX IF NOT EXISTS discovery_task ON discovery_turns(qid,task);
    CREATE INDEX IF NOT EXISTS recent_discovery ON discovery_events(finishedAt,id);
    CREATE UNIQUE INDEX IF NOT EXISTS running_discovery ON discovery_events(qid) WHERE status='running';
    CREATE TABLE IF NOT EXISTS discovery_roster(qid TEXT PRIMARY KEY,en TEXT,zh TEXT);
    CREATE TABLE IF NOT EXISTS discovery_queue(position INTEGER PRIMARY KEY,qid TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS discovery_coverage(
      id INTEGER PRIMARY KEY,release TEXT,updatedAt INTEGER,total INTEGER,attempted INTEGER,
      active INTEGER,ready INTEGER,deferred INTEGER,running INTEGER);
  `);
  const get = db.prepare('SELECT data FROM discovery WHERE release<=? AND qid=? ORDER BY release DESC LIMIT 1');
  const save = db.prepare('INSERT OR REPLACE INTO discovery VALUES(?,?,?)');
  function atomic(fn) {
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
  function read(qid) {
    return currentRecord(qid, get.get(release, qid)?.data || '{}');
  }
  // INSERT OR REPLACE gives each changed row a fresh rowid. Only deserialize
  // changes since the previous scheduler tick, never cached HTML or responses.
  const records = new Map();
  const versions = new Map();
  let cursor = 0, version;
  function snapshot() {
    if (version !== release) { version = release; cursor = 0; records.clear(); versions.clear(); }
    for (const row of db.prepare('SELECT rowid,qid,release,data FROM discovery WHERE rowid>? AND release<=? ORDER BY rowid')
      .iterate(cursor, release)) {
      cursor = row.rowid;
      if (versions.get(row.qid) > row.release) continue;
      versions.set(row.qid, row.release);
      records.set(row.qid, currentRecord(row.qid, row.data));
    }
    return records;
  }
  const interrupt = db.prepare("UPDATE discovery_events SET status='interrupted',finishedAt=leaseUntil WHERE status='running' AND leaseUntil<=?");
  const finish = db.prepare("UPDATE discovery_events SET status=?,phase=?,finishedAt=?,leaseUntil=0 WHERE qid=? AND status='running'");
  let rosterRelease;
  db.prepare('DELETE FROM responses WHERE expires < ?').run(Date.now() - 86400_000);
  return {
    close: () => db.close(),
    read, snapshot,
    publish: (now, queue, counts) => atomic(() => {
      interrupt.run(now);
      if (rosterRelease !== release) {
        db.exec('DELETE FROM discovery_roster');
        const insert = db.prepare('INSERT INTO discovery_roster VALUES(?,?,?)');
        for (const {id,names} of schools.values()) insert.run(id,names.en,names.zh);
      }
      db.exec('DELETE FROM discovery_queue');
      queue.slice(0,3).forEach((qid,i) => db.prepare('INSERT INTO discovery_queue VALUES(?,?)').run(i+1,qid));
      db.prepare('INSERT OR REPLACE INTO discovery_coverage VALUES(1,?,?,?,?,?,?,?,?)')
        .run(release,now,schools.size,counts.attempted,counts.active,counts.ready,counts.deferred,counts.running);
      rosterRelease = release;
    }),
    rankedTask(qid, at) {
      const rows = db.prepare(`SELECT t.task,t.legacy,e.status,e.phase FROM discovery_events e
        LEFT JOIN discovery_turns t ON t.event=e.id AND t.qid=e.qid
        WHERE e.qid=? AND e.startedAt=? LIMIT 2`).all(qid,at);
      if (rows.length !== 1) return;
      const [row] = rows;
      if (row.status === 'quarantined' && row.phase === 'evidence' && row.legacy === null) return row.task;
    },
    bindDiscovery: (qid, token, key) => atomic(() => {
      const prior = read(qid);
      if (prior.leaseToken !== token) throw Error('Expired discovery lease');
      const history = db.prepare(`SELECT e.id,e.calls,e.phase,e.status FROM discovery_events e
        LEFT JOIN discovery_turns t ON e.id=t.event
        WHERE e.qid=? AND e.status!='running' AND t.event IS NULL
        AND (e.calls>0 OR e.phase IN ('model','picks','evidence')) ORDER BY e.id LIMIT 1`).get(qid);
      const known = db.prepare('SELECT legacy FROM discovery_turns WHERE qid=? ORDER BY event LIMIT 1').get(qid);
      const charged = db.prepare(`SELECT 1 FROM discovery_turns t JOIN discovery_events e ON t.event=e.id
        WHERE t.qid=? AND t.task=? AND e.calls>0 LIMIT 1`).get(qid,key);
      const legacy = history || (!known && (prior.model || prior.phase==='model') ? prior : null);
      const reference = known?.legacy || (legacy && fingerprint(legacy));
      const saved = db.prepare(`INSERT INTO discovery_turns(event,qid,task,legacy)
        SELECT id,qid,?,? FROM discovery_events WHERE qid=? AND status='running'
        ON CONFLICT(event) DO NOTHING`).run(key,reference,qid);
      if (!saved.changes && !db.prepare(`SELECT 1 FROM discovery_turns t JOIN discovery_events e ON e.id=t.event
        WHERE t.qid=? AND e.status='running' AND t.task=?`).get(qid,key)) throw Error('Discovery task changed');
      return {reference,lookupOnly:Boolean(charged)};
    }),
    progress(qid, token, phase, usage) {
      atomic(() => {
        if (read(qid).leaseToken !== token) return;
        db.prepare("UPDATE discovery_events SET phase=?,calls=calls+?,inputTokens=coalesce(?,inputTokens)," +
          "outputTokens=coalesce(?,outputTokens) WHERE qid=? AND status='running'")
          .run(phase, usage?.started ? 1 : 0, usage?.input ?? null, usage?.output ?? null, qid);
      });
    },
    update: (qid, fn) => atomic(() => {
      const before = read(qid);
      const patch = fn(before);
      if (!patch) return;
      const next = { ...before, ...patch };
      if (patch.leaseToken) {
        const now = patch.startedAt;
        interrupt.run(now);
        db.prepare('DELETE FROM discovery_queue WHERE qid=?').run(qid);
        db.prepare("INSERT INTO discovery_events(qid,startedAt,status,phase,leaseUntil) VALUES(?,?,'running','inspect',?)")
          .run(qid,now,next.leaseUntil);
      } else if (before.leaseToken && patch.leaseToken === null) {
        finish.run(next.status,next.phase,Date.now(),qid);
      } else if (before.leaseToken && patch.leaseUntil) {
        db.prepare("UPDATE discovery_events SET leaseUntil=? WHERE qid=? AND status='running'").run(next.leaseUntil,qid);
      }
      save.run(release, qid, JSON.stringify(next));
      return next;
    }),
    reserve: (host, now, delay = 1200) => atomic(() => {
      const due = db.prepare('SELECT due FROM hosts WHERE host=?').get(host)?.due || now;
      if (due - now > 10000) throw Error('Host in backoff');
      db.prepare('INSERT OR REPLACE INTO hosts VALUES (?,?)').run(host, Math.max(now, due) + delay);
      return Math.max(due - now, 0);
    }),
    cached(url) {
      const row = db.prepare('SELECT * FROM responses WHERE url=?').get(url);
      if (!row || row.expires <= Date.now()) return;
      if (!row.body) throw Object.assign(Error('Backoff ' + row.status), { status: row.status });
      return gunzipSync(row.body, { maxOutputLength: 3 * 1024 ** 2 }).toString();
    },
    remember(url, body, error) {
      const status = error?.status || 0;
      const fails = error ? (db.prepare('SELECT failures FROM responses WHERE url=?').get(url)?.failures || 0) + 1 : 0;
      const ttl = fails ? Math.max(error.retryAfterMs || 0, Math.min(3600_000, 60000 * 2 ** Math.min(6, fails))) : 900_000;
      const expires = Date.now() + ttl;
      db.prepare('INSERT OR REPLACE INTO responses VALUES (?,?,?,?,?)')
        .run(url, expires, fails, error ? null : gzipSync(body), status);
      if ([429, 503].includes(status)) db.prepare('UPDATE hosts SET due=max(due,?) WHERE host=?')
        .run(expires, new URL(url).host);
    },
  };
}
