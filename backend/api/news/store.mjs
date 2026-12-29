import { reloadRoster, schools } from '../../pipelines/news/discovery/catalog.mjs';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';

export function catalog() {
  const ids = new Set(schools.keys());
  if (!ids.size || [...ids].some(id => !/^Q[1-9]\d*$/.test(id))) throw Error('Invalid school catalog');
  return ids;
}

function field(value, max) {
  if (typeof value !== 'string' || !value.trim() || value.length > max || /[\x00-\x1f]/.test(value)) {
    throw Error('Invalid news field');
  }
  return value.trim();
}

export function normalizeNews(item) {
  const url = new URL(field(item.url, 4096));
  if (url.protocol !== 'https:' || url.username || url.password) throw Error('Invalid URL');
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (/^(utm_.*|fbclid|gclid)$/i.test(key)) url.searchParams.delete(key);
  }
  if (!['official', 'media'].includes(item.sourceType)) throw Error('Invalid source type');
  const date = field(item.publishedAt, 40);
  if (!/^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(date)
    || new Date(date.slice(0, 10)).toISOString().slice(0, 10) !== date.slice(0, 10)) {
    throw Error('Expected ISO timestamp with time zone');
  }
  return {
    title: field(item.title, 1024), url: url.href, publishedAt: new Date(date).toISOString(),
    source: field(item.source, 256), language: Intl.getCanonicalLocales(field(item.language, 40))[0],
    sourceType: item.sourceType,
  };
}

const pageSize = 8;
const scanLimit = 512;
const digest = fields => createHash('sha256').update(JSON.stringify(fields)).digest('hex');
const cursorFor = (qid, { publishedAt, url }) =>
  Buffer.from([qid, publishedAt, url].join('\n')).toString('base64url');

function trilingual(item) {
  if (!item.title.trim() || !item.summary?.trim() || !item.source.trim()
    || !['official','media'].includes(item.sourceType) || !(Date.parse(item.publishedAt) <= Date.now())) return false;
  let original;
  try {
    const url = new URL(item.url);
    if (url.protocol !== 'https:' || url.username || url.password) return false;
    original = new Intl.Locale(item.language);
  } catch { return false; }
  return ['en', 'zh', 'ja'].every(target => {
    if (original.language === target && (target !== 'zh' || original.maximize().script === 'Hans')) return true;
    const title = item.translations?.[target]?.title.trim();
    const summary = item.summaryTranslations?.[target]?.summary.trim();
    return title && title !== item.title.trim() && summary && summary !== item.summary.trim();
  });
}

// Match the formal publisher's canonicalURL without loading the feed parsers into the API.
function publicationKey(qid, value) {
  const url = new URL(value);
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (/^(?:utm_[^=]+|fbclid|gclid|yclid|mc_[^=]+|ref|ref_src|ref_url)$/i.test(key)) url.searchParams.delete(key);
  }
  return digest([qid, url.pathname === '/' ? url.href : url.href.replace(/\/$/, '')]);
}

function publicationCheck(db) {
  const tables = db.prepare(`SELECT name FROM sqlite_master WHERE type='table' AND name IN
    ('aggregate_agent_gate','aggregate_agent_releases','aggregate_publications','aggregate_items')`).all();
  if (tables.some(t => t.name === 'aggregate_items') || (tables.length && tables.length !== 3)) return () => false;
  const receipt = tables.length && db.prepare(`
    SELECT g.binding=r.binding AS bound, r.draft, r.decision, p.fingerprint, r.released, p.released_at
    FROM (SELECT ? AS news_key) k
    LEFT JOIN aggregate_agent_gate g ON g.news_key=k.news_key
    LEFT JOIN aggregate_agent_releases r ON r.news_key=k.news_key
    LEFT JOIN aggregate_publications p ON p.news_key=k.news_key
    WHERE g.news_key IS NOT NULL OR r.news_key IS NOT NULL OR p.news_key IS NOT NULL LIMIT 1`);
  return (qid, item) => {
    const { url, title, publishedAt, source, language, sourceType } = item;
    const key = publicationKey(qid, url);
    const row = receipt && receipt.get(key);
    // The formal Agent path also stores an explicit original in both translation tables.
    const en = item.translations?.en, summary = item.summaryTranslations?.en;
    if (!row) return en?.model !== 'original' && summary?.model !== 'original';
    if (!row.bound || !row.draft || row.released !== row.released_at
      || row.fingerprint !== digest([qid, url, title, publishedAt, source, language, sourceType])
      || en?.model !== 'original' || summary?.model !== 'original'
      || en.title !== title || summary.summary !== item.summary) return false;
    try {
      const { decision } = JSON.parse(row.decision);
      return decision.verdict === 'approved' && decision.key === key && decision.draft === row.draft;
    } catch { return false; }
  };
}

export function openStore(path = process.env.NEWS_DB ?? 'backend/api/news/news.sqlite', ids, { readOnly = false } = {}) {
  const db = new DatabaseSync(path, { readOnly });
  db.exec("PRAGMA busy_timeout = 5000;");
  if (!readOnly) db.exec(`
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS refresh (qid TEXT PRIMARY KEY, updatedAt TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS news (
      qid TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL, publishedAt TEXT NOT NULL,
      source TEXT NOT NULL, language TEXT NOT NULL, sourceType TEXT NOT NULL,
      status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')), PRIMARY KEY(qid,url)
    );
    CREATE INDEX IF NOT EXISTS recent_news ON news(qid,status,publishedAt DESC,url);
    CREATE TABLE IF NOT EXISTS news_titles (
      qid TEXT NOT NULL, original TEXT NOT NULL, language TEXT NOT NULL,
      target TEXT NOT NULL CHECK(target IN ('en','zh','ja')), title TEXT NOT NULL,
      model TEXT NOT NULL, translatedAt TEXT NOT NULL,
      PRIMARY KEY(qid, original, language, target)
    );
    CREATE TABLE IF NOT EXISTS news_details (
      qid TEXT, url TEXT, original TEXT, summary TEXT, author TEXT, next INTEGER,
      PRIMARY KEY(qid,url,original)
    );
    CREATE TABLE IF NOT EXISTS news_summaries (
      qid TEXT, original TEXT, language TEXT, target TEXT, summary TEXT NOT NULL,
      model TEXT NOT NULL, translatedAt TEXT NOT NULL, PRIMARY KEY(qid,original,language,target)
    );
  `);
  const details = db.prepare('SELECT summary,author FROM news_details WHERE qid=? AND url=? AND original=?');
  const summaries = db.prepare('SELECT target,summary,model,translatedAt FROM news_summaries ' +
    'WHERE qid=? AND original=? AND language=?');
  const translations = db.prepare(`SELECT target,title,model,translatedAt FROM news_titles
    WHERE qid=? AND original=? AND language=?`);
  function localize(qid, item) {
    const rows = translations.all(qid, item.title, item.language);
    if (rows.length) item.translations = Object.fromEntries(rows.map(({target, ...row}) =>
      [target, { ...row, language: target === 'zh' ? 'zh-Hans' : target, source: 'machine' }]));
    const info = details.get(qid, item.url, item.title);
    if (info?.author) item.author = info.author;
    if (info?.summary) {
      item.summary = info.summary;
      const localized = summaries.all(qid, info.summary, item.language);
      if (localized.length) item.summaryTranslations = Object.fromEntries(localized.map(({target, ...row}) =>
        [target, { ...row, language: target === 'zh' ? 'zh-Hans' : target, source: 'machine' }]));
    }
    // Curated associations only. Never accept an arbitrary image URL from a feed.
    if (qid === 'Q49112' && item.url === 'https://www.futurity.org/asteroids-carbon-3356282/') {
      item.image = {
        path: '/news/bennu.png', credit: 'NASA GSFC / University of Arizona',
        license: 'Public domain', source: 'https://commons.wikimedia.org/wiki/File:Bennu.png',
      };
    }
    return item;
  }
  const published = publicationCheck(db);
  const range = condition => db.prepare(`
    SELECT title,url,publishedAt,source,language,sourceType FROM news
    WHERE qid=? AND status='approved' ${condition} ORDER BY publishedAt DESC,url LIMIT ?
  `);
  const latest = range('');
  const tied = range('AND publishedAt=? AND url>?');
  const older = range('AND publishedAt<?');
  const anchor = db.prepare("SELECT 1 FROM news WHERE qid=? AND url=? AND publishedAt=? AND status='approved'");
  function page(qid, cursor) {
    const first = cursor === undefined;
    const items = first ? latest.all(qid, pageSize).map(row => localize(qid, row)) : [];
    const result = { schemaVersion: 1, entityId: qid, updatedAt: timestamp.get(qid)?.updatedAt ?? null, items };
    if (first && items.length < pageSize) return result;
    let boundary = items.at(-1);
    if (!first) {
      if (!cursor || cursor.length > 8192 || !/^[\w-]+$/.test(cursor)) return null;
      const [id, publishedAt, url] = Buffer.from(cursor, 'base64url').toString().split('\n');
      boundary = { publishedAt, url };
      if (id !== qid || !url || cursorFor(qid, boundary) !== cursor || !anchor.get(qid, url, publishedAt)) return null;
    }
    // Two index ranges preserve the mixed sort directions without scanning newer pages.
    let remaining = scanLimit;
    for (const [statement, ...args] of [[tied, boundary.publishedAt, boundary.url], [older, boundary.publishedAt]]) {
      for (const row of statement.iterate(qid, ...args, remaining)) {
        remaining--;
        const item = localize(qid, row);
        if (!trilingual(item) || !published(qid, item)) continue;
        if (items.length === pageSize) {
          result.nextCursor = cursorFor(qid, items.at(-1));
          return result;
        }
        for (const group of [item.translations, item.summaryTranslations]) {
          for (const entry of Object.values(group)) {
            delete entry.model;
            delete entry.translatedAt;
          }
        }
        items.push(item);
      }
    }
    return result;
  }
  const timestamp = db.prepare('SELECT updatedAt FROM refresh WHERE qid=?');
  const save = db.prepare(`
    INSERT INTO news(qid,url,title,publishedAt,source,language,sourceType,status)
    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(qid,url) DO UPDATE SET
      title=excluded.title,publishedAt=excluded.publishedAt,source=excluded.source,
      language=excluded.language,sourceType=excluded.sourceType
    WHERE news.status='approved' AND excluded.status='approved'
  `);
  const stamp = db.prepare('INSERT OR REPLACE INTO refresh(qid,updatedAt) VALUES(?,?)');
  function has(qid) {
    if (ids) return ids.has(qid);
    reloadRoster();
    return schools.has(qid);
  }
  function check(qid) {
    if (!has(qid)) throw Error('Unknown school');
  }
  function transaction(begin, action) {
    db.exec(begin);
    try {
      const result = action();
      db.exec('COMMIT');
      return result;
    } catch (error) {
      db.exec('ROLLBACK');
      throw error;
    }
  }
  return {
    check,
    has,
    published: () => new Set(db.prepare("SELECT DISTINCT qid FROM news WHERE status='approved'").all().map(r => r.qid)),
    close: () => db.close(),
    updatedAt: id => timestamp.get(id)?.updatedAt ?? null,
    list(qid, cursor) {
      check(qid);
      return transaction('BEGIN', () => page(qid, cursor));
    },
    ingest(qid, items, { pending = false, now = new Date() } = {}) {
      check(qid);
      if (!Array.isArray(items) || !items.length) throw Error('No news returned');
      const rows = items.map(normalizeNews);
      transaction('BEGIN IMMEDIATE', () => {
        for (const row of rows) {
          save.run(qid, row.url, row.title, row.publishedAt, row.source, row.language, row.sourceType,
            pending ? 'pending' : 'approved');
        }
        stamp.run(qid, now.toISOString());
      });
    },
    review(qid, url, status) {
      check(qid);
      if (!db.prepare("UPDATE news SET status=? WHERE qid=? AND url=?").run(status, qid, url).changes) {
        throw Error('Unknown news item');
      }
    },
  };
}
