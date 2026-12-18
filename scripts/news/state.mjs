import { DatabaseSync } from 'node:sqlite';
import { gzipSync, gunzipSync } from 'node:zlib';
import { release } from './catalog.mjs';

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
  `);
  const get = db.prepare('SELECT data FROM discovery WHERE release=? AND qid=?');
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
    return JSON.parse(get.get(release, qid)?.data || '{}');
  }
  db.prepare('DELETE FROM responses WHERE expires < ?').run(Date.now() - 86400_000);
  return {
    close: () => db.close(),
    read,
    update: (qid, fn) => atomic(() => {
      const before = read(qid);
      const patch = fn(before);
      if (!patch) return;
      const next = { ...before, ...patch };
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
