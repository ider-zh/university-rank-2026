import { DatabaseSync } from 'node:sqlite';
import { release, schools } from '../../scripts/news/catalog.mjs';
import { needsDiscovery } from '../../scripts/news/discover.mjs';

// Run from the collector to include its configured NEWS_QIDS. No HTTP or model calls.
const db = new DatabaseSync(process.env.NEWS_DB, {readOnly:true});
const state = new DatabaseSync(process.env.NEWS_STATE_DB, {readOnly:true});
const records = new Map(state.prepare('SELECT qid,data FROM discovery WHERE release=?')
  .all(release).map(r => [r.qid, JSON.parse(r.data)]));
const configured = new Set((process.env.NEWS_QIDS || '').split(',').filter(id => schools.has(id)));
const now = Date.now();
const news = db.prepare("SELECT qid,title,language FROM news WHERE status='approved'").all();
const published = new Set(news.map(r => r.qid));
const details = db.prepare(`SELECT count(i.summary) AS summaries,count(i.author) AS authors,
  count(CASE WHEN i.author IS NOT NULL AND i.summary IS NOT NULL THEN 1 END) AS both
  FROM news n JOIN news_details i ON n.qid=i.qid AND n.url=i.url AND n.title=i.original
  WHERE n.status='approved'`).get();
details.translations = db.prepare(`SELECT s.target,count(*) AS total FROM news_summaries s
  WHERE EXISTS (SELECT 1 FROM news n JOIN news_details i ON n.qid=i.qid AND n.url=i.url AND n.title=i.original
    WHERE n.status='approved' AND n.qid=s.qid AND n.language=s.language AND i.summary=s.original)
  GROUP BY s.target`).all();
// Titles no target could satisfy: closed with a recorded gap instead of an endless retry.
try {
  details.gaps = db.prepare('SELECT target,count(*) AS total FROM news_target_retry WHERE gap=1 GROUP BY target').all();
} catch { details.gaps = null; }
const titles = db.prepare('SELECT target FROM news_titles WHERE qid=? AND original=? AND language=?');
const available = { en:0, zh:0, ja:0 };
let translated = 0;
for (const row of news) {
  const locale = new Intl.Locale(row.language);
  const langs = new Set(titles.all(row.qid, row.title, row.language).map(r => r.target));
  translated += langs.size;
  if (locale.language !== 'zh' || locale.maximize().script === 'Hans') langs.add(locale.language);
  for (const key of Object.keys(available)) if (langs.has(key)) available[key]++;
}

const ids = [...schools.keys()];
const extra = ids.filter(id => !configured.has(id));
const read = id => records.get(id) || {};
function summary(pool) {
  const count = predicate => pool.filter(predicate).length;
  const attempted = count(id => read(id).attemptedAt);
  return {
    total: pool.length, attempted, unattempted: pool.length - attempted,
    eligible: count(id => needsDiscovery(id, read(id), now)),
    active: count(id => read(id).active), published: count(id => published.has(id)),
    scheduled: count(id => configured.has(id) || read(id).active),
  };
}
const reasons = {};
let inFlight = 0;
for (const id of ids) {
  const {reason,leaseUntil} = read(id);
  if (leaseUntil > now) inFlight++;
  if (reason) reasons[reason] = (reasons[reason] || 0) + 1;
}
const latest = ids.filter(id => read(id).attemptedAt)
  .sort((a,b) => read(b).attemptedAt - read(a).attemptedAt).slice(0,10).map(id => {
    const { status, model, reason, nextRetry, elapsedMs, phase, checks } = read(id);
    return { id, configured: configured.has(id), status, model, reason, elapsedMs, phase, checks,
      nextRetry: nextRetry ? new Date(nextRetry).toISOString() : null };
  });
const next = db.prepare('SELECT next FROM discovery_schedule WHERE id=1').get()?.next;
console.log(JSON.stringify({
  release, asOf: new Date(now).toISOString(), all: summary(ids), configured: summary([...configured]),
  outsideConfigured: summary(extra), approved: news.length, translated, available, details,
  inFlight, reasons, nextDiscovery: next ? new Date(next).toISOString() : null, latest,
}, null, 2));
state.close();
db.close();
