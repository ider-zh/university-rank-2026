import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';

function read(path) {
  return JSON.parse(readFileSync(new URL('../../' + path, import.meta.url), 'utf8'));
}

export function catalog() {
  const { release } = read('src/data/catalog.json');
  const { universities } = read('public/data/' + release + '/ranking.json');
  const ids = new Set(universities.map(({ id }) => id));
  if (!ids.size || [...ids].some(id => !/^Q[1-9]\d*$/.test(id))) throw Error('Invalid school catalog');
  return ids;
}

function field(value, max) {
  if (typeof value !== 'string' || !value.trim() || value.length > max || /[\x00-\x1f]/.test(value)) {
    throw Error('Invalid news field');
  }
  return value.trim();
}

function normalize(item) {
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

export function openStore(path = process.env.NEWS_DB ?? 'backend/news/news.sqlite', ids = catalog()) {
  const db = new DatabaseSync(path);
  db.exec("PRAGMA busy_timeout = 5000; PRAGMA journal_mode = WAL;");
  db.exec(`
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
  const latest = db.prepare(`
    SELECT title,url,publishedAt,source,language,sourceType FROM news
    WHERE qid=? AND status='approved' ORDER BY publishedAt DESC,url LIMIT 20
  `);
  const timestamp = db.prepare('SELECT updatedAt FROM refresh WHERE qid=?');
  const save = db.prepare(`
    INSERT INTO news(qid,url,title,publishedAt,source,language,sourceType,status)
    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(qid,url) DO UPDATE SET
      title=excluded.title,publishedAt=excluded.publishedAt,source=excluded.source,
      language=excluded.language,sourceType=excluded.sourceType
    WHERE news.status='approved' AND excluded.status='approved'
  `);
  const stamp = db.prepare('INSERT OR REPLACE INTO refresh(qid,updatedAt) VALUES(?,?)');
  function check(qid) {
    if (!ids.has(qid)) throw Error('Unknown school');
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
    has: id => ids.has(id),
    close: () => db.close(),
    updatedAt: id => timestamp.get(id)?.updatedAt ?? null,
    list(qid) {
      check(qid);
      return transaction('BEGIN', () => ({
        schemaVersion: 1, entityId: qid, updatedAt: timestamp.get(qid)?.updatedAt ?? null,
        items: latest.all(qid).map(item => localize(qid, item)),
      }));
    },
    ingest(qid, items, { pending = false, now = new Date() } = {}) {
      check(qid);
      if (!Array.isArray(items) || !items.length) throw Error('No news returned');
      const rows = items.map(normalize);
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
