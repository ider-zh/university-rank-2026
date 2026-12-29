// Private operator commands only. The dispatcher never opens the live DB for writing.
import { createHash } from 'node:crypto';
import { statSync } from 'node:fs';
import { userInfo } from 'node:os';
import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';
import { normalizeNews } from '../../../api/news/store.mjs';
import { canonicalURL } from '../discovery/aggregate.mjs';
import { release, schools } from '../discovery/catalog.mjs';
import { publishedIds } from './published.mjs';

const digest = fields => createHash('sha256').update(JSON.stringify(fields)).digest('hex');
function keyOf(qid,url) {
  const original = canonicalURL(url);
  if (!original) throw Error('Invalid original');
  return digest([qid,original]);
}
const content = row => digest([row.qid,row.url,row.title,row.publishedAt,row.source,row.language,row.sourceType]);
const seconds = ms => Math.floor(ms/1000);
function requireWrite(result) {
  if (result.changes!==1) throw Error('Expected a single database write');
}
function atomic(db, action) {
  db.exec('BEGIN IMMEDIATE');
  try {
    const result = action();
    db.exec('COMMIT');
    return result;
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

export function initReview(db) {
  atomic(db, () => {
    db.exec(`
    DROP TRIGGER IF EXISTS count_pending;
    CREATE TABLE IF NOT EXISTS aggregate_items(
      news_key TEXT PRIMARY KEY, qid TEXT NOT NULL, url TEXT NOT NULL, fingerprint TEXT NOT NULL,
      admitted_at INTEGER NOT NULL, UNIQUE(qid,url));
    CREATE TABLE IF NOT EXISTS aggregate_links(
      news_key TEXT NOT NULL, day TEXT NOT NULL, provider TEXT NOT NULL
        CHECK(provider IN ('google','google-rss','gdelt')), qid TEXT NOT NULL, n INTEGER NOT NULL,
      linked_at INTEGER NOT NULL, owner INTEGER NOT NULL CHECK(owner IN (0,1)),
      PRIMARY KEY(day,provider,qid,n));
    CREATE INDEX IF NOT EXISTS by_item ON aggregate_links(news_key);
    CREATE TABLE IF NOT EXISTS aggregate_reviews(
      news_key TEXT PRIMARY KEY, verdict TEXT NOT NULL CHECK(verdict IN ('approved','rejected')),
      reviewed_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS aggregate_review_audit(
      news_key TEXT PRIMARY KEY, account TEXT NOT NULL, reviewer TEXT NOT NULL,
      fingerprint TEXT NOT NULL, reviewed_at INTEGER NOT NULL, verdict TEXT NOT NULL);
    CREATE VIEW IF NOT EXISTS aggregate_evidence AS
      SELECT i.news_key,i.fingerprint,r.reviewed_at,l.owner,
        CASE l.provider WHEN 'gdelt' THEN 'gdelt' ELSE 'googleNews' END channel
      FROM aggregate_items i JOIN aggregate_reviews r USING(news_key)
      JOIN news a USING(qid,url) JOIN aggregate_links l USING(news_key,qid)
      JOIN candidates c ON (c.day,c.provider,c.qid,c.n)=(l.day,l.provider,l.qid,l.n)
      WHERE a.status='approved' AND r.verdict='approved' AND l.linked_at=c.at
        AND l.linked_at BETWEEN i.admitted_at AND r.reviewed_at
        AND ((l.owner=1 AND l.linked_at=i.admitted_at AND c.result='added' AND c.reason='pending')
          OR (l.owner=0 AND c.result='duplicate' AND c.reason='review'));
    CREATE TRIGGER IF NOT EXISTS aggregate_review_guard BEFORE UPDATE OF status ON news
      WHEN NEW.status!=OLD.status AND EXISTS(
        SELECT 1 FROM aggregate_items i WHERE i.qid=OLD.qid AND i.url=OLD.url
          AND NOT EXISTS (SELECT 1 FROM aggregate_reviews r
            WHERE r.news_key=i.news_key AND r.verdict=NEW.status))
      BEGIN SELECT RAISE(ABORT,'Use the aggregate review command'); END;
    `);
    // SQLite defers checking a view's dependencies until it is read.
    db.prepare('SELECT news_key,fingerprint,reviewed_at,owner,channel FROM aggregate_evidence LIMIT 0').all();
  });
}

// The resolved article can differ from the feed URL. Capture the identity here,
// in the same commit as the pending row, before any review can run.
export function admitCandidate(db,job,n,item,ms) {
  const qid = job[2], row = normalizeNews(item), at = seconds(ms);
  const key = keyOf(qid,row.url);
  return atomic(db, () => {
    if (!db.prepare(`UPDATE candidates SET result='added',reason='pending',at=?
      WHERE day=? AND provider=? AND qid=? AND n=? AND result IN ('raw','quarantine')`)
      .run(at,...job,n).changes) {
      if (db.prepare('SELECT 1 FROM aggregate_links WHERE day=? AND provider=? AND qid=? AND n=? AND news_key=?')
        .get(...job,n,key)) return key;
      throw Error('Candidate unavailable');
    }
    db.prepare(`INSERT INTO news(qid,url,title,publishedAt,source,language,sourceType,status)
      VALUES(?,?,?,?,?,?,?,'pending')`).run(qid,row.url,row.title,row.publishedAt,row.source,row.language,row.sourceType);
    db.prepare('INSERT OR REPLACE INTO refresh VALUES(?,?)').run(qid,new Date(ms).toISOString());
    db.prepare('INSERT INTO aggregate_items VALUES(?,?,?,?,?)').run(key,qid,row.url,content({qid,...row}),at);
    db.prepare('INSERT INTO aggregate_links VALUES(?,?,?,?,?,?,1)').run(key,...job,n,at);
    return key;
  });
}

// Additional channels require the exact verified original in the same school.
// Fuzzy title matches, GNews comparisons and post-review sightings never qualify.
export function linkDuplicate(db,job,n,row,ms) {
  const at = seconds(ms), key = keyOf(job[2],row.url);
  atomic(db, () => {
    if (!db.prepare(`UPDATE candidates SET result='duplicate',reason='review',at=?
        WHERE day=? AND provider=? AND qid=? AND n=? AND result IN ('raw','quarantine')`).run(at,...job,n).changes) return;
    db.prepare(`INSERT INTO aggregate_links SELECT news_key,?,?,?,?,?,0 FROM aggregate_items i
      WHERE news_key=? AND admitted_at<=? AND NOT EXISTS
        (SELECT 1 FROM aggregate_reviews r WHERE r.news_key=i.news_key)`).run(...job,n,at,key,at);
  });
}

export function decide(db,key,verdict,ms,reviewer=userInfo().username) {
  return atomic(db, () => {
    ms ??= Date.now();
    if (!/^[\p{L}\p{N}_.@-][\p{L}\p{N}_.@ -]{0,79}$/u.test(reviewer)) throw Error('Invalid reviewer');
    const prior = db.prepare('SELECT verdict FROM aggregate_reviews WHERE news_key=?').get(key);
    if (prior?.verdict===verdict) return;
    if (prior) throw Error('Decision already recorded');
    const row = db.prepare(`SELECT * FROM aggregate_items JOIN news USING(qid,url)
      WHERE news_key=? AND status='pending'`).get(key);
    if (!row || row.fingerprint!==content(row) || seconds(ms)<row.admitted_at) throw Error('Invalid pending item');
    if (!db.prepare(`SELECT 1 FROM aggregate_links l JOIN candidates c USING(day,provider,qid,n)
      WHERE news_key=? AND owner=1 AND c.result='added' AND c.reason='pending'
        AND l.linked_at=c.at AND l.linked_at=? AND l.qid=?`).get(key,row.admitted_at,row.qid))
      throw Error('Missing admission');
    requireWrite(db.prepare('INSERT INTO aggregate_review_audit VALUES(?,?,?,?,?,?)')
      .run(key,userInfo().username,reviewer,row.fingerprint,seconds(ms),verdict));
    requireWrite(db.prepare('INSERT INTO aggregate_reviews VALUES(?,?,?)').run(key,verdict,seconds(ms)));
    requireWrite(db.prepare('UPDATE news SET status=? WHERE qid=? AND url=?').run(verdict,row.qid,row.url));
  });
}

// Explicit cutover. A schema alone is not evidence of historical coverage.
export function initLive(db,ms) {
  atomic(db, () => {
    if (db.prepare("SELECT 1 FROM sqlite_master WHERE name IN ('candidates','aggregate_items','aggregate_reviews')").get())
      throw Error('Expected live database');
    db.prepare('SELECT qid,url,title,publishedAt,source,language,sourceType,status FROM news LIMIT 0').all();
    db.prepare('SELECT qid,updatedAt FROM refresh LIMIT 0').all();
    const ledger = db.prepare(`SELECT count(*) n FROM sqlite_master WHERE type='table'
      AND name IN ('aggregate_coverage','aggregate_publications')`).get().n;
    if (ledger) {
      // Reconstructing just one table would falsely certify historical zeros.
      if (ledger!==2 || !db.prepare("SELECT 1 FROM aggregate_coverage WHERE id=1 AND typeof(since)='integer' AND since>0").get())
        throw Error('Incomplete publication ledger');
      db.prepare('SELECT channel,news_key,fingerprint,reviewed_at,released_at,release_day FROM aggregate_publications LIMIT 0').all();
      return;
    }
    db.exec(`
      CREATE TABLE IF NOT EXISTS aggregate_coverage(id INTEGER PRIMARY KEY CHECK(id=1), since INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS aggregate_publications(
        channel TEXT NOT NULL CHECK(channel IN ('googleNews','gdelt')),
        news_key TEXT NOT NULL, fingerprint TEXT NOT NULL, reviewed_at INTEGER NOT NULL,
        released_at INTEGER NOT NULL CHECK(released_at>=reviewed_at),
        release_day TEXT GENERATED ALWAYS AS (date(released_at+28800,'unixepoch')) STORED NOT NULL,
        UNIQUE(channel,release_day,news_key), PRIMARY KEY(news_key,channel));
    `);
    db.prepare('INSERT INTO aggregate_coverage VALUES(1,?)').run(seconds(ms ?? Date.now()));
  });
}

export function publish(review,live,key,now=Date.now) {
  // Reviews are terminal. Keep the live insert, refresh and all receipts in one
  // WAL transaction on one file, even if the operator process dies mid-command.
  // Read the decision and every source from the same review snapshot. A damaged
  // link must not silently drop a channel from the permanent receipt set.
  const links = review.prepare(`SELECT i.*,n.*,r.reviewed_at,e.channel,e.owner,
      (SELECT count(*) FROM aggregate_links l WHERE l.news_key=i.news_key) AS expected
    FROM aggregate_items i JOIN news n USING(qid,url)
    JOIN aggregate_reviews r USING(news_key) LEFT JOIN aggregate_evidence e USING(news_key)
    WHERE i.news_key=? AND n.status='approved' AND r.verdict='approved'`).all(key);
  const item = links[0];
  if (!item || !schools.has(item.qid) || key!==keyOf(item.qid,item.url) || item.fingerprint!==content(item))
    throw Error('Approved item required');
  if (links.length!==item.expected || !links.some(l=>l.owner)) throw Error('Incomplete admission evidence');
  const channels = new Set(links.map(l=>l.channel));
  return atomic(live, () => {
    const prior = live.prepare('SELECT * FROM aggregate_publications WHERE news_key=?').all(key);
    if (prior.length) {
      if (prior.length!==channels.size || prior.some(r=>!channels.has(r.channel) ||
          r.fingerprint!==item.fingerprint || r.reviewed_at!==item.reviewed_at ||
          r.released_at!==prior[0].released_at)) throw Error('Receipt conflict');
      return prior[0].released_at;
    }
    const {qid,url,title,publishedAt,source,language,sourceType} = item;
    // Never adopt a pre-existing official, pending or rejected live row.
    const original = canonicalURL(url);
    if (live.prepare('SELECT url FROM news WHERE qid=?').all(qid).some(r=>canonicalURL(r.url)===original))
      throw Error('Existing live item');
    const coverage = live.prepare('SELECT since FROM aggregate_coverage WHERE id=1').get();
    const ms = now(), at = seconds(ms);
    if (!coverage || coverage.since>at) throw Error('Publication coverage required');
    requireWrite(live.prepare(`INSERT INTO news(qid,url,title,publishedAt,source,language,sourceType,status)
      VALUES(?,?,?,?,?,?,?,'approved')`).run(qid,url,title,publishedAt,source,language,sourceType));
    requireWrite(live.prepare('INSERT OR REPLACE INTO refresh(qid,updatedAt) VALUES(?,?)').run(qid,new Date(ms).toISOString()));
    const record = live.prepare(`INSERT INTO aggregate_publications
      (channel,news_key,fingerprint,reviewed_at,released_at) VALUES(?,?,?,?,?)`);
    for (const channel of channels) requireWrite(record.run(channel,key,item.fingerprint,item.reviewed_at,at));
    return at;
  });
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  process.umask(0o077);
  const [command,path,key,livePath,...extra] = process.argv.slice(2);
  if (extra.length || !path || !(command==='init-live' ? process.argv.length===4 :
      ['approved','rejected','publish'].includes(command) && /^[0-9a-f]{64}$/.test(key) &&
      (command==='publish')===Boolean(livePath))) throw Error('Expected init-live LIVE, approved|rejected REVIEW KEY, or publish REVIEW KEY LIVE');
  // The full service roster also validates but includes schools outside the
  // dispatch rotation. Check the same pinned membership before opening a writer.
  publishedIds(release,schools);
  if (process.env.NEWS_ROSTER && ['approved','rejected'].includes(command))
    throw Error('Use the private interactive review command');
  statSync(path);
  const db = new DatabaseSync(path,{readOnly:command==='publish'});
  let live;
  try {
    db.exec('PRAGMA busy_timeout=5000');
    if (command==='init-live') initLive(db);
    else if (command==='publish') {
      statSync(livePath);
      live = new DatabaseSync(livePath);
      live.exec('PRAGMA busy_timeout=5000');
      console.log(publish(db,live,key));
    } else decide(db,key,command);
  } finally {
    live?.close();
    db.close();
  }
}
