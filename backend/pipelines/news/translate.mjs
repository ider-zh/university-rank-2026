import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';
import { setTimeout as sleep } from 'node:timers/promises';
import { newsModel, requireDispatch } from '../../agents/news/model.mjs';
import { initTranslations, reserved, translateBatch, resumeQueued, recoverInterrupted } from './translation-ledger.mjs';
import { schools, reloadRoster } from './discovery/catalog.mjs';
import { sources } from './discovery/sources.mjs';
import { discoverBatch, needsDiscovery } from './discovery/discover.mjs';
import { openState } from './discovery/state.mjs';

// The translator has one event loop. Claim synchronously before the first await.
const inferNews = newsModel();
const pending = new Set();
const languages = ['en', 'zh', 'ja'];

export async function translateNext(db, infer = inferNews, now = Date.now()) {
  initTranslations(db);
  const rows = db.prepare("SELECT n.qid,n.title,n.language,r.tries FROM news n LEFT JOIN news_retry r " +
    "ON n.qid=r.qid AND n.title=r.original AND n.language=r.language WHERE n.status='approved' " +
    "AND coalesce(r.next,0)<=? GROUP BY n.qid,n.title,n.language ORDER BY max(n.publishedAt) DESC").iterate(now);
  const exists = db.prepare('SELECT target FROM news_titles WHERE qid=? AND original=? AND language=?');
  const held = db.prepare('SELECT tries,next,gap FROM news_target_retry WHERE qid=? AND original=? AND language=? AND target=?');
  const jobs = [];
  for (const {qid, title, language, tries} of rows) {
    if (!schools.has(qid)) continue;
    if (jobs.length && (tries || qid !== jobs[0].key[0])) continue;
    const key = [qid, title, language];
    if (pending.has(JSON.stringify(key))) continue;
    const done = exists.all(...key).map(row => row.target);
    const locale = new Intl.Locale(language);
    if (locale.language !== 'zh' || locale.maximize().script === 'Hans') done.push(locale.language);
    // A target under its own backoff, or closed by a recorded gap, never joins a batch.
    const targets = languages.filter(lang => !done.includes(lang)).filter(lang => {
      const state = held.get(...key, lang);
      return (!state || (!state.gap && state.next <= now)) && !reserved(db,'title',key,lang);
    });
    if (targets.length) {
      const single = targets.some(lang => held.get(...key,lang));
      if (jobs.length && single) continue;
      if (jobs.length && jobs.reduce((n,j) => n+j.key[1].length, title.length) > 200) break;
      jobs.push({key, targets});
      if (single || tries || jobs.length === 4) break;
    }
  }
  if (!jobs.length) return 'idle';
  const claims = jobs.map(j => JSON.stringify(j.key));
  for (const id of claims) pending.add(id);
  try {
    return await translateBatch(db,'title',jobs,infer,now);
  } finally {
    for (const id of claims) pending.delete(id);
  }
}

// Translate only a supplied excerpt. A translation must never create an excerpt
// for an article without one, or alter its byline.
export async function translateSummaries(db, infer = inferNews, now = Date.now()) {
  initTranslations(db);
  const preferred = db.prepare('SELECT target FROM summary_cursor WHERE id=1').get().target;
  const rows = db.prepare(`SELECT DISTINCT n.qid,n.language,d.summary,t.target,r.tries
    FROM news n JOIN news_details d ON n.qid=d.qid AND n.url=d.url AND n.title=d.original
    CROSS JOIN (SELECT 'zh' target UNION ALL SELECT 'en' UNION ALL SELECT 'ja') t
    LEFT JOIN news_summaries s ON s.qid=n.qid AND s.original=d.summary AND s.language=n.language AND s.target=t.target
    LEFT JOIN summary_target_retry r ON r.qid=n.qid AND r.original=d.summary AND r.language=n.language AND r.target=t.target
    WHERE n.status='approved' AND d.summary IS NOT NULL AND s.target IS NULL AND coalesce(r.tries,0)<3 AND coalesce(r.next,0)<=?
    ORDER BY t.target=? DESC, r.next IS NULL, r.next, n.publishedAt DESC`);
  const batch = [];
  let size = 0;
  for (const {qid,summary,language,target,tries} of rows.iterate(now,preferred)) {
    if (pending.has(JSON.stringify([qid,summary,language,target]))) continue;
    const lang = new Intl.Locale(language);
    if (!schools.has(qid) || (lang.language === target && (target !== 'zh' || lang.maximize().script === 'Hans'))) continue;
    if (reserved(db,'summary',[qid,summary,language],target)) continue;
    if (batch.length && (tries || batch[0][0] !== qid || batch[0][3] !== target || size+summary.length > 320)) continue;
    batch.push([qid,summary,language,target]);
    size += summary.length;
    if (tries || batch.length === 3 || size > 240) break;
  }
  if (!batch.length) return 'idle';
  const claims = batch.map(row => JSON.stringify(row));
  for (const id of claims) pending.add(id);
  try {
    const target = batch[0][3];
    db.prepare('UPDATE summary_cursor SET target=? WHERE id=1').run(languages[(languages.indexOf(target)+1)%3]);
    const jobs = batch.map(([qid,summary,language,target]) => ({key:[qid,summary,language],targets:[target]}));
    return await translateBatch(db,'summary',jobs,infer,now);
  } finally {
    for (const id of claims) pending.delete(id);
  }
}

// Two bounded producers share a single model. Rotate lanes at each handoff, including after errors.
export function modelQueue(infer = inferNews, wait = sleep, log = console.log, width = 1) {
  const pending = [[], []];
  let running = 0, turn = 0;
  async function pump() {
    running++;
    while (pending.some(q => q.length)) {
      if (!pending[turn].length) turn = 1 - turn;
      const job = pending[turn].shift();
      turn = 1 - turn;
      for (;;) {
        const start = Date.now();
        try {
          if (job.qid) {
            reloadRoster();
            if (!schools.has(job.qid)) throw Error('School left roster');
          }
          const result = await infer(job.prompt, job.kind, job.usage, job.qid, job.context);
          log('inference', job.kind, 'ok', Date.now() - start);
          job.resolve(result);
          break;
        } catch (error) {
          if (error.category !== 'model-lease') log('inference', job.kind, error.category || 'local-error', Date.now() - start);
          if (error.category === 'model-lease' || error.category === 'model-backoff') {
            await wait(Math.min(error.retryAfterMs || 250, 1000));
            continue;
          }
          job.reject(error);
          await wait(Math.min(error.retryAfterMs || 500, 2000));
          break;
        }
      }
    }
    running--;
  }
  return kind => (prompt, _kind, usage, qid, context) => new Promise((resolve, reject) => {
    pending[kind === 'discovery' ? 0 : 1].push({ prompt, resolve, reject, kind, usage, qid, context });
    if (running < width) void pump();
  });
}

export function discoveryPlan(state, now, attempts = 0, rotate = true) {
  const records = state.snapshot?.();
  const fresh = [], retries = [];
  const counts = { attempted:0, active:0, ready:0, deferred:0, running:0 };
  for (const id of schools.keys()) {
    const data = records ? (records.get(id) || {}) : state.read(id);
    if (data.attemptedAt) counts.attempted++;
    if (sources.has(id) || data.active) counts.active++;
    if (data.leaseUntil > now) counts.running++;
    else if (needsDiscovery(id, data, now)) {
      if (data.attemptedAt) retries.push([id,data.attemptedAt]);
      else fresh.push(id);
    } else if (data.nextRetry > now && needsDiscovery(id,{...data,nextRetry:0},now)) counts.deferred++;
  }
  retries.sort((a,b) => a[1] - b[1]);
  counts.ready = fresh.length + retries.length;
  const queue = [];
  let f = 0, r = 0;
  while (queue.length < counts.ready) {
    const retryFirst = (attempts + (rotate ? queue.length : 0) + 1) % 10 === 0;
    queue.push(r < retries.length && (retryFirst || f === fresh.length) ? retries[r++][0] : fresh[f++]);
  }
  return { queue, counts };
}

export function discoveryOrder(state, now, retryFirst = false) {
  return discoveryPlan(state, now, retryFirst ? 9 : 0, false).queue;
}

export function publishPlan(state, attempts, now = Date.now()) {
  reloadRoster();
  const { queue, counts } = discoveryPlan(state, now, attempts);
  state.publish(now, queue, counts);
  return queue;
}

function option(key, fallback, min, max) {
  const value = Number(process.env[key]);
  return Number.isInteger(value) && value >= min && value <= max ? value : fallback;
}

async function run() {
  requireDispatch();
  let draining = false;
  process.on('SIGTERM', () => { draining = true; });
  const db = new DatabaseSync(process.env.NEWS_DB);
  recoverInterrupted(db);
  const state = openState();
  const lanes = modelQueue(inferNews, sleep, console.log, 8);
  const concurrency = option('NEWS_DISCOVERY_CONCURRENCY', 12, 1, 16);
  const interval = option('NEWS_DISCOVERY_INTERVAL_MS', 1000, 1000, 600000);
  db.exec('PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS discovery_schedule (id INTEGER PRIMARY KEY,next INTEGER);' +
    'INSERT OR IGNORE INTO discovery_schedule VALUES(1,0)');
  const schedule = db.prepare('UPDATE discovery_schedule SET next=? WHERE id=1 AND next<=?');
  let attempts = 0;
  async function discover() {
    while (!draining) {
      try {
        const now = Date.now();
        if (!schedule.run(now + interval, now).changes) {
          await sleep(Math.min(1000, interval));
          continue;
        }
        const [qid] = publishPlan(state, attempts, now);
        if (!qid) { await sleep(30000); continue; }
        const job = discoverBatch([qid], { state, infer: lanes('discovery'), limit: 1 });
        // discoverBatch claims synchronously before awaiting network I/O.
        let result;
        try {
          publishPlan(state, ++attempts);
        } finally {
          [result] = await job;
          publishPlan(state, attempts);
        }
        if (result) console.log('discovery', JSON.stringify(result));
      } catch {
        console.warn('discovery scheduler-error');
        await sleep(15000);
      }
    }
  }
  async function reconcile() {
    while (!draining) {
      try {
        if (await resumeQueued(db)==='idle') await sleep(10000);
      } catch {
        console.warn('translation receipt lookup failed');
        await sleep(15000);
      }
    }
  }
  async function translate() {
    let title = true, idle = 0;
    while (!draining) {
      const kind = title ? 'title' : 'summary';
      const task = title ? translateNext : translateSummaries;
      title = !title;
      const start = Date.now();
      try {
        reloadRoster();
        const result = await task(db, lanes(kind));
        if (result === 'idle') {
          if (++idle >= 2) { idle = 0; await sleep(10000); }
        } else {
          idle = 0;
          console.log('translation', kind, result, Date.now()-start);
        }
      } catch (error) {
        console.warn('translation', kind, error.category || 'local-error', Date.now()-start);
        await sleep(2000);
      }
    }
  }
  // A new deployment may inherit the old 30-minute timer. Only shorten it to the new interval.
  db.prepare('UPDATE discovery_schedule SET next=min(next,?) WHERE id=1').run(Date.now()+interval);
  await Promise.all([reconcile(), ...Array.from({length:8}, translate), ...Array.from({length:concurrency}, discover)]);
  state.close();
  db.close();
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await run();
