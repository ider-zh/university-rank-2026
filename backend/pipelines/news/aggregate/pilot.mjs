import { DatabaseSync } from 'node:sqlite';
import { compareResponse } from './gnews.mjs';
import { createHash } from 'node:crypto';
import { statSync, readFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { resolveGroup,confirmPage,refreshIndex,initQueue,checkNext,verificationSlot,reserveDirect } from './originals.mjs';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { PILOT } from '../discovery/aggregate-runner.mjs';
import { aggregateFetchText } from '../discovery/aggregate-fetch.mjs';
import { canonicalURL, gdeltQuery, googleNewsRSSURL, parseGDELT, parseGoogleNews,
  titleDedupeKey } from '../discovery/aggregate.mjs';
import { identity, release, schools } from '../discovery/catalog.mjs';
import { crawlRules, failureCode, safeURL } from '../discovery/network.mjs';
import { articleDetails, visibleURL } from '../discovery/verified.mjs';
import { publishedIds } from './published.mjs';
import { GLOBAL_GAP, DOC_GAP, DOC, RSS, beijingDay, rssURL, isRSSSearch, initializeDispatch, budgetDue, dispatchPlan } from './dispatch.mjs';
export { GLOBAL_GAP, beijingDay };
import { selectItems } from '../discovery/items.mjs';
import { openStore } from '../../../api/news/store.mjs';
import { initReview, admitCandidate, linkDuplicate } from './publication.mjs';

const DAY = 86400000;
const BATCH = 2;
// Three slots were attempted on launch day. A step of three over five schools
// puts the two deferred schools first next day, then visits every starting slot.
export function pilotOrder(day) {
  const days = (Date.parse(day) - Date.parse('2026-12-24')) / DAY;
  const offset = ((3 * days % PILOT.length) + PILOT.length) % PILOT.length;
  return [...PILOT.slice(offset), ...PILOT.slice(0, offset)];
}
const errorOf = category => Object.assign(Error(category), {category});
const key = (title, publisher) => titleDedupeKey(title, publisher).replace(/[^\p{L}\p{N}]/gu,'');
const sameTitle = (row, item) => key(row.title,row.publisher) === key(item.title,item.source || item.publisher)
  && Math.abs(Date.parse(row.publishedAt) - Date.parse(item.publishedAt)) <= 2 * DAY;

// Only fetch known editorial hosts, never arbitrary subdomains or Google redirects.
const editorial = new Set([
  'news.harvard.edu','seas.harvard.edu','www.seas.harvard.edu','hms.harvard.edu',
  'hsph.harvard.edu','www.hsph.harvard.edu','www.hbs.edu','hls.harvard.edu',
  'news.yale.edu','medicine.yale.edu','environment.yale.edu','som.yale.edu',
  'www.ox.ac.uk','www.cs.ox.ac.uk','www.maths.ox.ac.uk','www.cam.ac.uk','news.mit.edu',
]);

function providerError(message) {
  if (/rate[\s_-]*limit|one request every|too many requests|please limit (?:your )?requests|quota exceeded|\b429\b/i.test(message))
    throw Object.assign(errorOf('rate-limit'), {status:429});
  if (/invalid (?:query|operator|parameter|timespan)|query (?:is |was )?(?:invalid|too|must|contains)|syntax error|phrase (?:is )?too short|unknown operator|unrecognized operator|problem with (?:your |the )?query/i.test(message))
    throw errorOf('query-error');
}

export function parseResults(provider, body, school, now, diagnostic = {}) {
  body = body.replace(/^\uFEFF/, '').trim();
  if (!body) throw errorOf('empty-body');
  if (provider === 'google' || provider === 'google-rss') {
    if (!/<rss\b/i.test(body) || !/<channel\b/i.test(body)) throw errorOf('invalid-rss');
    diagnostic.raw = (body.match(/<item\b/gi) || []).length;
    try { return parseGoogleNews(body, school, {now,preserveSlash:true}).filter(r=>r.title && r.title.length<=1024); }
    catch { throw errorOf('invalid-rss'); }
  }
  let json;
  try { json = JSON.parse(body); } catch {
    providerError(body.slice(0,1024));
    throw errorOf('invalid-json');
  }
  if (typeof json === 'string') providerError(json);
  if (!json || Array.isArray(json) || typeof json !== 'object') throw errorOf('invalid-envelope');
  const message = [json.error?.message,json.error?.code,json.error,json.message,json.status,json.code,json.detail]
    .filter(value => typeof value === 'string' || typeof value === 'number').join(' ');
  providerError(message);
  if (json.error || json.errors?.length || json.success === false || Number(json.status) >= 400 ||
      Number(json.code) >= 400 || /^(?:error|fail(?:ed|ure)?)$/i.test(json.status))
    throw errorOf('provider-error');
  // An empty object has no documented success semantics. Never turn it into
  // an empty search result, even if the HTTP response was successful.
  if (!Object.keys(json).length) throw errorOf('empty-object');
  if (!Object.hasOwn(json,'articles')) throw errorOf('missing-articles');
  if (!Array.isArray(json.articles)) throw errorOf('invalid-articles');
  diagnostic.raw = json.articles.length;
  const articles = json.articles.filter(a => a && typeof a.title === 'string' && a.title.trim()
    && typeof a.url === 'string' && typeof a.seendate === 'string');
  const rows = parseGDELT({articles}, school, {now,preserveSlash:true});
  if (diagnostic.raw && !rows.length) throw errorOf('no-usable-articles');
  return rows;
}

function network(db, fetchText, now, wait, scheduled, limit) {
  const policies = new Map();
  async function get(url, gap, kind, job, parse, claim) {
    const host = new URL(url).host;
    const last = db.prepare('SELECT * FROM hosts WHERE host=?').get(host);
    if (last?.backoff > now()) throw errorOf('host-backoff');
    const global = scheduled ? db.prepare('SELECT max(at) at FROM hosts').get().at : null;
    const due = Math.max(last ? last.at+gap : 0,global ? global+GLOBAL_GAP : 0);
    if (due > now()) {
      if (scheduled && job[1]==='google-rss' && kind!=='query')
        db.prepare("UPDATE dispatcher SET provider=?,due=?,busy=0 WHERE id=1").run(kind==='index'?'index':'original',due);
      do { await wait(Math.max(0,due-now())); } while (scheduled && due>now());
      if (scheduled) db.exec('UPDATE dispatcher SET due=0,busy=1 WHERE id=1');
    }
    // One durable debit per transport attempt, including rules and errors.
    // Never let a rules fetch consume the final slot and then send a query.
    db.exec('BEGIN IMMEDIATE');
    let request;
    try {
      const sent=now();
      if (scheduled && budgetDue(db,sent,limit)) throw errorOf('budget-exhausted');
      if (claim) claim(sent);
      request=db.prepare('INSERT INTO requests(day,provider,qid,kind,at) VALUES(?,?,?,?,?)')
        .run(beijingDay(sent),job[1],job[2],kind,sent).lastInsertRowid;
      db.prepare('INSERT OR REPLACE INTO hosts VALUES(?,?,?,?)').run(host,sent,last?.failures || 0,last?.backoff || 0);
      db.exec('COMMIT');
    } catch (error) {
      if (db.isTransaction) db.exec('ROLLBACK');
      throw error;
    }
    const response = {};
    let failures = last?.failures || 0;
    let backoff = last?.backoff || 0;
    let outcome = 'ok';
    try {
      const text = await fetchText(url, {
        timeoutMs: host === 'api.gdeltproject.org' ? 40000 : 16000,
        onResponse: meta => Object.assign(response,meta),
      });
      response.status ??= 200;
      if (!/<rss\b/i.test(text.slice(0,512)) &&
          /(?:g-recaptcha|hcaptcha|\/sorry\/|unusual traffic|verify (?:that )?you are human|captcha|access denied|just a moment\.\.\.)/i.test(text.slice(0,6000)) &&
          !/^\s*\{/.test(text)) throw Object.assign(errorOf('access-challenge'),{status:403});
      if (!parse) {
        if (kind === 'original') failures = 0;
        return text;
      }
      response.bytes = Buffer.byteLength(text);
      response.digest = createHash('sha256').update(text).digest('hex');
      const rows = parse(text,response);
      response.parsed = rows.length;
      outcome = rows.length ? 'articles' : 'empty-list';
      failures = 0;
      return rows;
    } catch (error) {
      outcome = failureCode(error);
      response.status ??= error.status;
      response.retryAfterMs = Math.max(response.retryAfterMs || 0,error.retryAfterMs || 0);
      if (kind === 'robots' && error.status === 404) {
        if (scheduled && host===DOC) db.prepare('UPDATE schedule SET rules_until=?').run(now()+6*3600000);
        return '';
      }
      if ([401,403,429,503].includes(error.status) || (host===RSS && error.status>=300 && error.status<400)) {
        const base = [429,503].includes(error.status) ? 900_000 : 6*3600000;
        backoff = Math.max(backoff,now()+Math.min(DAY, base * 2 ** Math.min(7,failures)));
        failures++;
      } else if (scheduled && (host===RSS || (host===DOC &&
          (error.status>=500 || ['network-timeout','network-error'].includes(outcome))))) {
        // A transient DOC outage must not consume a fresh school every 90s.
        backoff = Math.max(backoff,now()+900_000);
      }
      throw error;
    } finally {
      const at = now();
      if (response.retryAfterMs) backoff = Math.max(backoff,at+response.retryAfterMs);
      db.prepare('UPDATE hosts SET at=?,failures=?,backoff=? WHERE host=?').run(at,failures,backoff,host);
      if (parse || scheduled) db.prepare('INSERT INTO diagnostics VALUES(?,?,?,?,?,?,?,?,?)').run(
        request,response.status ?? null,outcome,response.raw ?? null,response.parsed ?? null,
        response.bytes ?? null,response.digest ?? null,response.retryAfterMs || 0,at);
    }
  }
  return async (url,kind,job,parse,claim) => {
    const u = safeURL(url);
    if (!u) throw errorOf('unsafe-url');
    if (scheduled && (u.host===RSS || job[1]==='google-rss' && kind==='query')) {
      if (!isRSSSearch(url,kind,job[1],identity(job[2]))) throw errorOf('unsafe-rss-route');
      return get(url,GLOBAL_GAP,kind,job,parse,claim);
    }
    const gap = kind === 'query' ? (u.hostname === DOC ? DOC_GAP : 10_000) : 2000;
    // The dispatcher survives multiple days. Never memoize a rejected fetch
    // or extend the lifetime of a cached 404 on a process restart.
    let policy = policies.get(u.host);
    if (!policy || policy.until<=now()) {
      const expires = scheduled && u.host===DOC && db.prepare('SELECT rules_until FROM schedule').get().rules_until;
      const cached = expires>now();
      const text = cached ? '' : await get(u.origin+'/robots.txt',gap,'robots',job);
      if (/<html\b/i.test(text)) throw errorOf('invalid-robots');
      policy = {text,until:cached ? expires : now()+6*3600000};
      policies.set(u.host,policy);
    }
    const rules = policy.text;
    const delay = crawlRules(rules,decodeURIComponent(u.pathname + u.search));
    return get(url, Math.max(delay,gap),kind,job,parse,claim);
  };
}

function lookup(db, row) {
  const url = canonicalURL(row.url);
  return db.prepare('SELECT url,title,publishedAt,source FROM news').all()
    .find(item => canonicalURL(item.url) === url || sameTitle(row,item));
}

async function verify(row, school, load, job, now) {
  const u = safeURL(row.url);
  if (!u || !school.owns(u.href) || (!editorial.has(u.host) && !visibleURL(u.href,school.website,school)) || u.search ||
      !/^\/[\w./%-]{6,}$/.test(u.pathname) || /\/(?:login|admin|users?|blogs?|people|events?|jobs?|search|redirect|wp-admin|uploads?)\b/i.test(decodeURIComponent(u.pathname)))
    throw errorOf('unverified-origin');
  if (row.publisherDomain && !school.owns('https://' + row.publisherDomain)) throw errorOf('publisher-mismatch');
  const rss=job[1]==='google-rss';
  if (rss && u.hostname.replace(/^www\./,'')!==row.publisherDomain) throw errorOf('publisher-mismatch');
  let reason;
  const html = await load(u.href,'original',job);
  if (rss) return confirmPage(html,{url:u.href,title:titleDedupeKey(row.title,row.publisher),
    date:Date.parse(row.publishedAt)},row,school,now());
  const page = articleDetails(html,u.href,code => { reason = code; });
  if (!page) throw errorOf(reason || 'article-metadata');
  const [item] = selectItems([page],{name:school.query,list:u.href,path:/^\//,language:page.language},now());
  if (!item || !sameTitle(row,item)) throw errorOf('title-or-date-mismatch');
  return item;
}

export async function pilot({path, live, fetchText=aggregateFetchText, now=Date.now, wait=sleep, googleFixture=false, scheduled=false, googleMode='off', continuous=false,cachePath,comparePython=false}) {
  // The legacy five-school Google path is only for offline fixtures.
  if (googleFixture && (scheduled || fetchText === aggregateFetchText)) throw Error('Offline transport required');
  const ids = scheduled ? publishedIds(release,schools) : PILOT;
  const providers = googleFixture ? ['gdelt','google'] : ['gdelt'];
  const day = beijingDay(now());
  if (!path || !live || path === live) throw Error('Separate review and live databases required');
  // File IDs on Windows can exceed Number.MAX_SAFE_INTEGER.
  const src = statSync(live,{bigint:true});
  const dst = statSync(path,{throwIfNoEntry:false,bigint:true});
  if (dst && dst.dev===src.dev && dst.ino===src.ino) throw Error('Live database collision');
  const production = new DatabaseSync(live,{readOnly:true});
  production.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=3000');
  const review = openStore(path,new Set(ids));
  const db = new DatabaseSync(path);
  try {
    db.exec('PRAGMA busy_timeout=3000; ' +
      'CREATE TABLE IF NOT EXISTS jobs(day,provider,qid,phase,reason,at,PRIMARY KEY(day,provider,qid));' +
      'CREATE TABLE IF NOT EXISTS candidates(day,provider,qid,n,article,result,reason,at,PRIMARY KEY(day,provider,qid,n));' +
      'CREATE TABLE IF NOT EXISTS requests(day,provider,qid,kind,at);' +
      'CREATE TABLE IF NOT EXISTS diagnostics(request_id INTEGER PRIMARY KEY,http INTEGER,outcome TEXT,raw INTEGER,parsed INTEGER,bytes INTEGER,digest TEXT,retry_ms INTEGER,finished_ms INTEGER);' +
      'CREATE TABLE IF NOT EXISTS hosts(host PRIMARY KEY,at,failures,backoff);');
    initReview(db);
    const limit=scheduled ? initializeDispatch(db,ids) : null;
    const load = network(db,fetchText,now,wait,scheduled,limit);
    const finish = (job,reason) => db.prepare("UPDATE jobs SET phase='done',reason=?,at=? WHERE day=? AND provider=? AND qid=?")
      .run(reason,Math.floor(now()/1000),...job);
    // A single flock owner can resume staged results. An interrupted network call
    // is ambiguous and must never be issued again during the same day.
    db.prepare("UPDATE jobs SET phase='done',reason='interrupted',at=? WHERE phase='request' OR (phase!='done' AND day!=? AND ?=0)")
      .run(Math.floor(now()/1000),day,Number(scheduled));
    if (scheduled) {
      initializeQueue(db,ids,day);
      if (googleMode==='rolling' && !db.prepare("SELECT 1 FROM jobs j JOIN candidates c USING(day,provider,qid) WHERE j.provider='google-rss' AND j.qid='Q13371' AND j.phase='done' AND j.reason IS NULL AND c.reason NOT IN ('publisher-mismatch','unverified-origin') LIMIT 1").get())
        throw Error('Harvard RSS validation required');
      const state = db.prepare('INSERT OR REPLACE INTO dispatcher VALUES(1,?,?,?,?)');
      const matching=googleMode==='rolling' && cachePath && statSync(cachePath,{throwIfNoEntry:false});
      if (scheduled && googleMode==='rolling') db.exec(
        'CREATE TABLE IF NOT EXISTS original_matches(day TEXT,qid TEXT,n INTEGER,reason TEXT,url TEXT,published INTEGER,at INTEGER,PRIMARY KEY(day,qid,n));'+
        'CREATE TABLE IF NOT EXISTS original_checks(checked TEXT,day TEXT,qid TEXT,n INTEGER,url TEXT,published INTEGER,result TEXT,at INTEGER,PRIMARY KEY(checked,qid,url));'+
        'CREATE INDEX IF NOT EXISTS by_check_url ON original_checks(url,at);');
      const first=!db.prepare("SELECT 1 FROM sqlite_master WHERE name='original_queue'").get();
      if (googleMode==='rolling') initQueue(db);
      // Preserve an idle dispatcher's scheduled wake across a maintenance
      // restart. In particular, don't run an extra original check at startup.
      if (continuous) {
        const wake=db.prepare('SELECT due FROM dispatcher WHERE id=1 AND busy=0').get()?.due;
        const delay=wake-now();
        if (delay>0) await wait(Math.min(delay,DAY));
      }
      const matchOptions={db,limit,cachePath,now,load,admit,ids,duplicate(row,job,n) {
        if (lookup(production,row)) {
          db.prepare("UPDATE candidates SET result='duplicate',reason='index-duplicate',at=? WHERE day=? AND provider=? AND qid=? AND n=?")
            .run(Math.floor(now()/1000),...job,n);
        } else if (lookup(db,row)) linkDuplicate(db,job,n,row,now());
        else return false;
        return true;
      }};
      const resolve=async (day,qid)=>{
        if (!matching || !ids.includes(qid)) return;
        state.run(googleMode,'original',0,1);
        try {
          await resolveGroup({...matchOptions,day,qid});
        } catch (error) {
          if (db.isTransaction) throw error;
          console.error('Original index unavailable');
        }
      };
      // Verify already staged candidates before taking new work, even after midnight.
      const pending = db.prepare("SELECT DISTINCT day FROM jobs WHERE phase='staged' AND provider IN ('gdelt','google-rss')").all();
      for (const row of pending) await reviewStaged(row.day);
      if (matching) {
        // Reindex prior curated feeds whose approved HTTPS upgrade was missed.
        if (first) for (const r of db.prepare("SELECT DISTINCT day,qid FROM original_matches WHERE reason='no-index' AND qid='Q34433' AND day>=?").all(beijingDay(now()-7*DAY)))
          await resolve(r.day,r.qid);
        const backlog=db.prepare("SELECT DISTINCT day,qid FROM candidates WHERE day>=? AND provider='google-rss' AND reason='unresolved-redirect' AND NOT EXISTS (SELECT 1 FROM original_matches m WHERE m.day=candidates.day AND m.qid=candidates.qid) ORDER BY day DESC LIMIT 12").all(beijingDay(now()-DAY));
        for (const row of backlog) await resolve(row.day,row.qid);
      }
      for (let i=0;continuous || i<BATCH;i++) {
        if (matching && verificationSlot(db,now(),limit)) {
          state.run(googleMode,'original',0,1);
          try {
            const checked=await checkNext(matchOptions);
            if (!checked && continuous) {
              const group=await refreshIndex(matchOptions);
              if (group) await resolve(group.day,group.qid);
            }
          } catch (error) {
            if (db.isTransaction) throw error;
            console.error('Original verification unavailable');
          }
        }
        const at = now();
        const row = dispatchPlan(db,at,googleMode,limit);
        if (googleMode==='probe' && (i>0 || !row.qid)) break;
        if (row.due>at && continuous) {
          state.run(googleMode,row.provider,row.due,0);
          await wait(Math.min(row.due-at,DAY));
          continue;
        }
        if (row.blocked>at || !row.qid) break;
        const school = identity(row.qid);
        if (!school) throw Error('Published school identity missing');
        const job = [beijingDay(at),row.provider,row.qid];
        state.run(googleMode,row.provider,0,1);
        let claimed=false, rows, sameResponse;
        try {
          const url = row.provider==='google-rss' ? rssURL(school) : gdeltQuery(school,{timespan:'30d',maxRecords:15}).url;
          rows = await load(url,'query',job,(body,diag)=>{
            const cutoff=now();
            const parsed=parseResults(row.provider,body,school,cutoff,diag);
            if (comparePython && googleMode==='rolling' && row.provider==='google-rss')
              sameResponse={body,cutoff};
            return parsed;
          },sent=>{
            // Date the attempt at dispatch, after any global wait. Moving to the
            // tail and claiming today's unique key is a single durable operation.
            job[0] = beijingDay(sent);
            db.prepare("INSERT INTO jobs VALUES(?,?,?,'request',NULL,NULL)").run(...job);
            db.prepare('UPDATE '+row.table+' SET turn=turn+? WHERE qid=?').run(ids.length,row.qid);
            claimed=true;
          });
        } catch (error) {
          if (db.isTransaction || error.code?.startsWith('ERR_SQLITE')) throw error;
          if (error.category==='budget-exhausted') {
            if (continuous) continue;
            break;
          }
          if (!claimed) {
            if (row.provider==='google-rss') throw error;
            // No search left the host. Keep the current school at the head.
            const reason = failureCode(error);
            db.prepare('UPDATE schedule SET pause_until=?,reason=?').run(now()+(reason==='robots-denied'?6*3600000:900000),reason);
            if (continuous) continue;
            break;
          }
          finish(job,failureCode(error));
          continue;
        }
        stage(job,rows);
        if (sameResponse) {
          try { compareResponse(db,job,sameResponse.body,school,sameResponse.cutoff,rows); }
          catch { console.error('GNews comparison unavailable'); }
          sameResponse=null;
        }
        await reviewStaged(job[0]);
        if (row.provider==='google-rss') await resolve(job[0],row.qid);
      }
      state.run(googleMode,null,0,0);
      return db.prepare("SELECT provider,qid,reason FROM jobs WHERE day=? AND provider IN ('gdelt','google-rss') ORDER BY rowid").all(beijingDay(now()));
    }
    for (const provider of providers) {
      for (const qid of pilotOrder(day)) {
        const job = [day,provider,qid];
        if (!db.prepare("INSERT OR IGNORE INTO jobs VALUES(?,?,?,'request',NULL,NULL)").run(...job).changes) continue;
        const school = identity(qid);
        let rows;
        try {
          if (!school) throw errorOf('identity');
          const url = provider === 'google' ? googleNewsRSSURL(school)
            : gdeltQuery(school,{timespan:'30d',maxRecords:15}).url;
          rows = await load(url,'query',job,(body,diag) => parseResults(provider,body,school,now(),diag));
        } catch (error) {
          finish(job,failureCode(error));
          continue;
        }
        stage(job,rows);
      }
    }
    await reviewStaged(day);
    return db.prepare('SELECT provider,qid,reason FROM jobs WHERE day=? ORDER BY rowid').all(day);

    function admit(job,n,item) {
      review.check(job[2]);
      admitCandidate(db,job,n,item,now());
    }
    function stage(job,rows) {
      db.exec('BEGIN IMMEDIATE');
      const add = db.prepare("INSERT INTO candidates VALUES(?,?,?,?,?,'raw',NULL,NULL)");
      rows.forEach((row,n) => add.run(...job,n,JSON.stringify(row)));
      db.prepare("UPDATE jobs SET phase='staged' WHERE day=? AND provider=? AND qid=?").run(...job);
      db.exec('COMMIT');
    }
    async function reviewStaged(day) {
    for (const {provider,qid} of db.prepare("SELECT * FROM jobs WHERE day=? AND phase='staged' ORDER BY rowid").all(day)) {
      if (scheduled && (!['gdelt','google-rss'].includes(provider) || !ids.includes(qid))) continue;
      const job = [day,provider,qid];
      const school = identity(qid);
      const records = db.prepare('SELECT * FROM candidates WHERE day=? AND provider=? AND qid=? ORDER BY n').all(...job);
      for (const {article,n,result} of records) {
        if (result !== 'raw') continue;
        const row = JSON.parse(article);
        const save = (status,reason) => db.prepare('UPDATE candidates SET result=?,reason=?,at=? WHERE day=? AND provider=? AND qid=? AND n=?')
          .run(status,reason,Math.floor(now()/1000),...job,n);
        if (provider==='google-rss' && (!row.publisherDomain || !school.owns('https://'+row.publisherDomain))) {
          save('quarantine','publisher-mismatch'); continue;
        }
        if (lookup(production,row)) { save('duplicate','live'); continue; }
        if (lookup(db,row)) { linkDuplicate(db,job,n,row,now()); continue; }
        if (new URL(row.url).hostname === 'news.google.com') {
          const links = recordsForSchool(db,day,qid).filter(r => r.provider === 'gdelt' && school.owns(r.url) && sameTitle(row,r) &&
            (provider!=='google-rss' || (new URL(r.url).hostname.replace(/^www\./,'')===row.publisherDomain &&
              Math.abs(Date.parse(row.publishedAt)-Date.parse(r.publishedAt))<=DAY)));
          if (links.length !== 1) { save('quarantine','unresolved-redirect'); continue; }
          row.url = links[0].url;
        }
        if (n >= 5) { save('quarantine','request-budget'); continue; }
        let item;
        try {
          const bounded=async (url,kind,job)=>{
            if (scheduled && googleMode==='rolling' && !reserveDirect(db,url,now(),limit)) throw errorOf('request-budget');
            return load(url,kind,job);
          };
          item = await verify(row,school,bounded,job,now);
        }
        catch (error) { save('quarantine',failureCode(error)); continue; }
        if (lookup(production,item)) { save('duplicate','live'); continue; }
        if (lookup(db,item)) { linkDuplicate(db,job,n,item,now()); continue; }
        // Admission commits the candidate, pending row and source link together.
        admit(job,n,item);
      }
      finish(job,null);
    }
    }
  } finally {
    db.close();
    review.close();
    production.close();
  }
}

function initializeQueue(db,ids,day) {
  db.exec('CREATE TABLE IF NOT EXISTS rotation(qid TEXT PRIMARY KEY,turn INTEGER NOT NULL UNIQUE);'+
    'CREATE TABLE IF NOT EXISTS schedule(release TEXT PRIMARY KEY, pause_until INTEGER, reason TEXT, rules_until INTEGER);'+
    'CREATE INDEX IF NOT EXISTS job_results ON jobs(phase,at);'+
    'CREATE INDEX IF NOT EXISTS candidate_results ON candidates(result,at);');
  const state = db.prepare('SELECT release FROM schedule').get();
  if (!state) {
    db.exec('BEGIN IMMEDIATE');
    const used = new Set(db.prepare("SELECT qid FROM jobs WHERE day=? AND provider='gdelt'").all(day).map(r=>r.qid));
    const add = db.prepare('INSERT INTO rotation VALUES(?,?)');
    const order = [...ids.filter(q=>!used.has(q)),...ids.filter(q=>used.has(q))];
    order.forEach((qid,i)=>add.run(qid,i));
    db.prepare('INSERT INTO schedule VALUES(?,0,NULL,0)').run(release);
    db.exec('COMMIT');
  } else {
    const queued = new Set(db.prepare('SELECT qid FROM rotation').all().map(r=>r.qid));
    if (state.release!==release || queued.size!==ids.length || ids.some(id=>!queued.has(id)))
      throw Error('Queue and published catalog differ');
  }
}

function recordsForSchool(db,day,qid) {
  return db.prepare('SELECT article FROM candidates WHERE day=? AND qid=?').all(day,qid).map(r=>JSON.parse(r.article));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.umask(0o077);
  try {
    process.chdir(process.env.NEWS_AGGREGATE_ROOT);
    const googleMode = statSync('google.mode',{throwIfNoEntry:false}) ? readFileSync('google.mode','utf8').trim() : 'off';
    if (!['probe','rolling','off'].includes(googleMode)) throw Error('Invalid mode');
    const proxy = new URL(process.env.HTTPS_PROXY);
    if (proxy.protocol!=='http:' || proxy.hostname!==process.env.NEWS_AGGREGATE_PROXY_HOST || proxy.port!=='7890') throw Error('Invalid proxy');
    const fetchText = (url,options)=>aggregateFetchText(url,{...options,
      proxyEnv:{PATH:'/usr/bin:/bin',HTTPS_PROXY:proxy.href,https_proxy:proxy.href}});
    await pilot({path:'state/pilot.sqlite',live:process.env.LIVE_NEWS_DB,scheduled:true,
      googleMode,continuous:googleMode!=='probe',fetchText,
      comparePython:statSync('gnews.compare',{throwIfNoEntry:false})?.isFile(),
      cachePath:join(dirname(process.env.LIVE_NEWS_DB),'discovery.sqlite')});
  } catch {
    console.error('Pilot interrupted');
    process.exitCode = 1;
  }
}
