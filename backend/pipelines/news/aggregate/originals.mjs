import {DatabaseSync} from 'node:sqlite';
import {gunzipSync} from 'node:zlib';
import {parse} from 'ultrahtml';
import {querySelectorAll as all} from 'ultrahtml/selector';
import {decodeHTML} from 'entities';
import {identity,release,normalize} from '../discovery/catalog.mjs';
import {titleDedupeKey} from '../discovery/aggregate.mjs';
import {sources,parseFeed,text} from '../discovery/sources.mjs';
import {safeURL,failureCode} from '../discovery/network.mjs';
import {selectItems,timestamp} from '../discovery/items.mjs';
import {articleDetails,visibleURL} from '../discovery/verified.mjs';
import {beijingDay,GLOBAL_GAP,remainingHttp} from './dispatch.mjs';

const DAY=86400000;
const label=s=>normalize(decodeHTML(s || '')).replace(/\s+/g,' ');
const host=u=>u.hostname.replace(/^www\./,'');
const close=(a,b)=>Math.abs(a-b)<=DAY;
const bad=reason=>{throw Object.assign(Error(reason),{category:reason});};

// No Google link is opened. The only pointers are from the existing collector's
// independently selected, successful official source or a curated feed profile.
export function indexRows(body,base,school,profile) {
  const root=safeURL(base);
  if (!root || !school.owns(root.href)) return [];
  let rows;
  if (/<(?:rss|feed)\b/i.test(body.slice(0,1000))) rows=parseFeed(body);
  else if (/<urlset\b/i.test(body.slice(0,1000)) && !/<!DOCTYPE/i.test(body)) {
    // lastmod is not a publication time. Require a news sitemap record.
    rows=[...body.matchAll(/<url(?:\s[^>]*)?>([\s\S]*?)<\/url>/gi)].slice(0,3000).map(([,s])=>{
      const field=k=>decodeHTML((s.match(new RegExp('<'+k+'>([^<]+)</'+k+'>','i'))?.[1]||'').trim());
      return {url:field('loc'),title:field('news:title'),date:field('news:publication_date')};
    });
  } else {
    rows=all(parse(body),'article').flatMap(node=>{
      const dates=all(node,'time').filter(t=>t.attributes.datetime);
      if (dates.length!==1) return [];
      return all(node,'a').map(a=>({url:a.attributes.href,title:text(a),date:dates[0].attributes.datetime}));
    });
  }
  return rows.slice(0,3000).flatMap(row=>{
    const link=row.url?.trim();
    // Honor only previously approved profile upgrades (e.g. Oxford CS).
    const u=safeURL(profile?.upgrade ? link?.replace(/^http:\/\//i,'https://') : link,root.href);
    const date=timestamp(row.date);
    const title=label(row.title);
    if (!u || u.origin!==root.origin || !school.owns(u.href) || u.search || u.href===root.href ||
        /\/(?:login|admin|users?|blogs?|people|events?|jobs?|search|redirect|wp-admin|uploads?)\b/i.test(decodeURIComponent(u.pathname)) ||
        !(profile ? profile.path.test(u.pathname) && (!profile.accept || profile.accept(row)) : visibleURL(u.href,base,school)) ||
        !Number.isFinite(date) || title.length<12 || title.length>1024) return [];
    return [{url:u.href,date,title,domain:host(u)}];
  });
}

export function matchPointer(row,entries,at) {
  const pub=Date.parse(row.publishedAt);
  if (!Number.isFinite(pub) || pub>at || pub<at-30*DAY) return {reason:'stale'};
  const title=label(titleDedupeKey(row.title,row.publisher));
  const own=entries.filter(e=>e.domain===row.publisherDomain);
  if (!own.length) return {reason:'no-index'};
  const exact=own.filter(e=>e.title===title);
  if (!exact.length) return {reason:'title-miss'};
  const valid=exact.filter(e=>close(pub,e.date) && e.date<=at && e.date>=at-30*DAY);
  if (!valid.length) return {reason:'date-miss'};
  if (new Set(valid.map(e=>e.url)).size!==1) return {reason:'ambiguous'};
  return {reason:'matched',...valid[0]};
}

export function confirmPage(body,match,row,school,now) {
  const url=match.url;
  if (match.title!==label(titleDedupeKey(row.title,row.publisher)) ||
      !close(match.date,Date.parse(row.publishedAt))) bad('index-mismatch');
  const doc=parse(body);
  const canon=all(doc,'link').filter(n=>n.attributes.rel==='canonical');
  if (canon.length!==1 || safeURL(canon[0].attributes.href,url)?.href!==url ||
      all(doc,'meta').some(n=>n.attributes.property==='og:url' && safeURL(n.attributes.content,url)?.href!==url) ||
      !school.owns(url) || host(new URL(url))!==row.publisherDomain) bad('canonical');
  let why;
  let page=articleDetails(body,url,k=>{why=k;});
  // MIT places the article's ISO time in a datePublished microdata container.
  if (!page && why==='article-metadata' && new URL(url).hostname==='news.mit.edu') {
    const times=all(doc,'div').filter(n=>n.attributes.itemprop==='datePublished')
      .flatMap(n=>all(n,'time')).map(n=>n.attributes.datetime);
    const h=all(doc,'h1');
    const meta=all(doc,'meta');
    const og=key=>meta.find(n=>n.attributes.property===key)?.attributes.content;
    const lang=all(doc,'html')[0]?.attributes.lang;
    if (times.length===1 && h.length===1 && og('og:type')==='article' &&
        label(og('og:title'))===label(text(h[0])) && /^en(?:-US)?$/i.test(lang))
      page={url,title:decodeHTML(text(h[0])).trim(),date:times[0],language:lang};
  }
  if (!page) bad(why||'article-metadata');
  const [item]=selectItems([page],{list:url,path:/^\//,name:school.query,language:page.language},now);
  if (!item || label(item.title)!==match.title || !close(Date.parse(item.publishedAt),match.date)
      || !close(Date.parse(item.publishedAt),Date.parse(row.publishedAt))) bad('page-mismatch');
  return item;
}

function indexed(cache,school,at) {
  const profile=sources.get(school.id);
  const data=JSON.parse(cache.prepare('SELECT data FROM discovery WHERE release=? AND qid=?').get(release,school.id)?.data || '{}');
  const urls=new Set([profile?.feed,profile?.list]);
  if (data.lastSuccess>at-7*DAY && visibleURL(data.lastSource,school.website,school)) urls.add(data.lastSource);
  const rows=[];
  for (const url of urls) {
    if (!url) continue;
    const hit=cache.prepare('SELECT body FROM responses WHERE url=? AND failures=0 AND expires>? AND length(body)<=3145728').get(url,at-DAY);
    if (!hit?.body) continue;
    try {
      const body=gunzipSync(hit.body,{maxOutputLength:3145728}).toString();
      rows.push(...indexRows(body,url,school,url===profile?.feed || url===profile?.list ? profile : null));
    } catch { /* Unusable index cannot authorize a request. */ }
  }
  return rows;
}

// Fixed university newsroom, never a URL supplied by an aggregator.
const report='https://news.stanford.edu/rss/index.xml';
export async function refreshIndex({db,cachePath,now,load,limit}) {
  db.exec('CREATE TABLE IF NOT EXISTS newsroom_cache(url TEXT PRIMARY KEY,at INTEGER,result TEXT,entries TEXT)');
  const qid='Q41506',school=identity(qid),at=now();
  const u=visibleURL(report,school.website,school);
  if (!u || remainingHttp(db,at,limit)<4 ||
      db.prepare('SELECT 1 FROM newsroom_cache WHERE url=? AND at>?').get(report,at-2*DAY) ||
      db.prepare('SELECT 1 FROM hosts WHERE host=? AND backoff>?').get(u.host,at)) return;
  const group=db.prepare("SELECT c.day,count(*) n FROM candidates c LEFT JOIN original_matches m ON c.day=m.day AND c.qid=m.qid AND c.n=m.n WHERE c.provider='google-rss' AND c.qid=? AND c.reason='unresolved-redirect' AND coalesce(m.reason,'no-index')='no-index' AND json_extract(c.article,'$.publisherDomain')=? AND c.day>=? GROUP BY c.day HAVING count(*)>=2 ORDER BY c.day DESC LIMIT 1")
    .get(qid,u.host,beijingDay(at-7*DAY));
  if (!group) return;
  const cache=new DatabaseSync(cachePath,{readOnly:true});
  try {
    if (cache.prepare('SELECT 1 FROM hosts WHERE host=? AND due>?').get(u.host,at) ||
        cache.prepare('SELECT 1 FROM responses WHERE url IN (?,?) AND failures>0 AND expires>?').get(report,u.origin+'/robots.txt',at)) return;
  } finally {cache.close();}
  db.prepare("INSERT OR REPLACE INTO newsroom_cache VALUES(?,?,'reserved','[]')").run(report,at);
  let entries=[],result;
  try {
    const body=await load(report,'index',[group.day,'google-rss',qid]);
    if (!/<(?:rss|feed)\b/i.test(body.slice(0,1000))) bad('invalid-index');
    entries=indexRows(body,report,school).filter(r=>/^\/stories\/20\d\d\/\d\d\//.test(new URL(r.url).pathname));
    result=entries.length?'ok':'empty';
  } catch (err) {
    if (err.code?.startsWith('ERR_SQLITE')) throw err;
    result=failureCode(err);
  }
  db.prepare('UPDATE newsroom_cache SET result=?,entries=? WHERE url=?').run(result,JSON.stringify(entries),report);
  if (entries.length) return {qid,day:group.day};
}

export async function resolveGroup({db,cachePath,day,qid,now,load,duplicate,admit}) {
  const school=identity(qid);
  if (!school) return;
  const provider='google-rss';
  const records=db.prepare("SELECT n,article FROM candidates WHERE day=? AND provider=? AND qid=? AND reason='unresolved-redirect' ORDER BY n").all(day,provider,qid);
  if (!records.length) return;
  const cache=new DatabaseSync(cachePath,{readOnly:true});
  try {
    cache.exec('PRAGMA query_only=ON; PRAGMA busy_timeout=500');
    const at=now();
    const entries=indexed(cache,school,at);
    if (qid==='Q41506' && db.prepare("SELECT 1 FROM sqlite_master WHERE name='newsroom_cache'").get()) {
      const extra=db.prepare("SELECT entries FROM newsroom_cache WHERE url=? AND result='ok' AND at>?").get(report,at-7*DAY);
      if (extra) entries.push(...JSON.parse(extra.entries));
    }
    const note=db.prepare('INSERT OR REPLACE INTO original_matches VALUES(?,?,?,?,?,?,?)');
    for (const {n,article} of records) {
      const row=JSON.parse(article);
      const m=matchPointer(row,entries,at);
      note.run(day,qid,n,m.reason,m.url||null,m.date||null,at);
      if (!m.url) continue;
      if (duplicate({...row,url:m.url},[day,provider,qid],n)) {
        note.run(day,qid,n,'duplicate',m.url,m.date,at);
        continue;
      }
    }
  } finally { cache.close(); }
}

// The durable queue is derived from committed matches. An attempt, including
// an interrupted reservation, consumes the URL for this evidence permanently.
export function initQueue(db) {
  db.exec('BEGIN IMMEDIATE');
  try {
  // Replace the old one-school-per-day key without forgetting any attempt,
  // including an interrupted reservation or the URL of a failed original.
  if (!db.prepare("SELECT pk FROM pragma_table_info('original_checks') WHERE name='url'").get().pk) {
    db.exec(`DROP VIEW IF EXISTS original_queue;
      CREATE TABLE checks_by_url(checked TEXT,day TEXT,qid TEXT,n INTEGER,url TEXT,published INTEGER,result TEXT,at INTEGER,
                                 PRIMARY KEY(checked,qid,url));
      INSERT INTO checks_by_url SELECT * FROM original_checks;
      DROP TABLE original_checks;
      ALTER TABLE checks_by_url RENAME TO original_checks;`);
  }
  db.exec(`CREATE TABLE IF NOT EXISTS newsroom_cache(url TEXT PRIMARY KEY,at INTEGER,result TEXT,entries TEXT);
    CREATE TABLE IF NOT EXISTS direct_attempts(url TEXT PRIMARY KEY,at INTEGER);
    CREATE VIEW IF NOT EXISTS original_queue AS
    SELECT m.day,m.qid,m.n,m.url,m.published,c.article,
           min(m.published,unixepoch(json_extract(c.article,'$.publishedAt'))*1000)+2592000000 expires
    FROM original_matches m JOIN candidates c ON c.day=m.day AND c.qid=m.qid AND c.n=m.n
    WHERE c.provider='google-rss' AND c.result='quarantine' AND c.reason='unresolved-redirect'
      AND m.reason='matched' AND NOT EXISTS (SELECT 1 FROM original_checks o WHERE o.url=m.url)
      AND NOT EXISTS (SELECT 1 FROM direct_attempts d WHERE d.url=m.url);
    CREATE INDEX IF NOT EXISTS queue_by_reason ON original_matches(reason,published);
    CREATE INDEX IF NOT EXISTS by_check_url ON original_checks(url,at);
    CREATE INDEX IF NOT EXISTS checks_by_school ON original_checks(qid,at);
    COMMIT;`);
  } catch (error) {
    if (db.isTransaction) db.exec('ROLLBACK');
    throw error;
  }
}

// A check or an index costs at most two requests. Leave at least two new
// provider searches between consecutive auxiliary operations across restarts.
export function verificationSlot(db,at,limit) {
  const last=db.prepare(`SELECT max(at) at FROM (
    SELECT max(at) at FROM requests WHERE kind IN ('index','original') OR (kind='robots' AND provider='google-rss')
    UNION ALL SELECT max(at) FROM original_checks
    UNION ALL SELECT max(at) FROM direct_attempts
    UNION ALL SELECT max(at) FROM newsroom_cache)`).get().at || 0;
  return beijingDay(at+420000)===beijingDay(at) &&
    remainingHttp(db,at,limit)>=4 &&
    db.prepare("SELECT count(*) n FROM requests WHERE kind='query' AND at>?").get(last).n>=2;
}

// Keep one full pair of intervening searches plus the next global gap
// between visits to an origin, even when the intermediate work is local.
function hostReady(db,host,at) {
  const h=db.prepare('SELECT * FROM hosts WHERE host=?').get(host);
  if (!h) return true;
  const last=db.prepare('SELECT max(at) at FROM hosts').get().at;
  return !(h.backoff>at) && !(h.at+3*GLOBAL_GAP>Math.max(at,last+GLOBAL_GAP));
}

export function reserveDirect(db,url,at,limit) {
  if (!verificationSlot(db,at,limit) || !hostReady(db,new URL(url).host,at) ||
      db.prepare('SELECT 1 FROM original_checks WHERE url=?').get(url)) return false;
  // Staged direct links run before the queue. A stream of them must not
  // capture every second search and starve older matched originals.
  const last=db.prepare('SELECT max(at) at FROM direct_attempts').get().at;
  if (last && last>=(db.prepare('SELECT max(at) at FROM original_checks').get().at||0)) {
    const waiting=db.prepare('SELECT url FROM original_queue WHERE expires>?').iterate(at+420000);
    for (const r of waiting) {
      const u=safeURL(r.url);
      if (u && hostReady(db,u.host,at)) return false;
    }
  }
  return !!db.prepare('INSERT OR IGNORE INTO direct_attempts VALUES(?,?)').run(url,at).changes;
}

export async function checkNext({db,cachePath,now,load,duplicate,admit,ids,limit}) {
    const at=now();
    if (!verificationSlot(db,at,limit)) return;
    const today=beijingDay(at);
    // A new arrival cannot jump ahead of an older waiting school indefinitely.
    // Re-enter the rotation at the time of the school's last completed turn.
    const choices=db.prepare(`WITH ready AS (SELECT q.*,
      max(coalesce((SELECT max(at) FROM original_checks o WHERE o.qid=q.qid),0),
          min(m.at) OVER (PARTITION BY q.qid)) priority
      FROM original_queue q JOIN original_matches m USING(day,qid,n)
      WHERE expires>? AND NOT EXISTS (SELECT 1 FROM direct_attempts x WHERE x.url=q.url))
      SELECT * FROM ready ORDER BY priority,expires,qid,n`).all(at+420000);
    if (!choices.length) return;
    const cache=new DatabaseSync(cachePath,{readOnly:true});
    try {
    const provider='google-rss';
    const evidence=cache.prepare('SELECT rowid FROM responses WHERE url=? AND expires>? AND failures=0 AND length(body) BETWEEN 1 AND 3145728');
    for (const c of choices) c.local=evidence.get(c.url,at)?.rowid;
    choices.sort((a,b)=>a.priority-b.priority ||
      Number(b.expires<at+DAY)-Number(a.expires<at+DAY) ||
      Number(!!b.local)-Number(!!a.local) || a.expires-b.expires);
    for (const {n,qid,day,article,url,published,local} of choices) {
      const row=JSON.parse(article);
      const school=ids.includes(qid) && identity(qid);
      const target=safeURL(url);
      if (!school || !target || !school.owns(url) || host(target)!==row.publisherDomain ||
          !close(published,Date.parse(row.publishedAt))) continue;
      const m={url,date:published,title:label(titleDedupeKey(row.title,row.publisher))};
      const u=new URL(m.url);
      if (db.prepare('SELECT 1 FROM hosts WHERE host=? AND backoff>?').get(u.host,at) ||
          (!local && !hostReady(db,u.host,at)) ||
          cache.prepare('SELECT 1 FROM hosts WHERE host=? AND due>?').get(u.host,at) ||
          cache.prepare('SELECT 1 FROM responses WHERE url IN (?,?) AND failures>0 AND expires>?').get(m.url,u.origin+'/robots.txt',at)) continue;
      if (duplicate({...row,url},[day,provider,qid],n)) {
        continue;
      }
      db.prepare("INSERT INTO original_checks VALUES(?,?,?,?,?,?,'reserved',?)").run(today,day,qid,n,m.url,m.date,at);
      let result;
      try {
        let body;
        if (local) {
          const hit=cache.prepare('SELECT body FROM responses WHERE rowid=? AND url=? AND expires>? AND failures=0').get(local,url,now());
          if (!hit?.body) bad('cache-expired');
          body=gunzipSync(hit.body,{maxOutputLength:3145728}).toString();
        } else body=await load(m.url,'original',[day,provider,qid]);
        const item=confirmPage(body,m,row,school,now());
        if (duplicate(item,[day,provider,qid],n)) {
          result='duplicate';
        } else {
          admit([day,provider,qid],n,item);
          result='pending';
        }
      } catch (err) {
        if (err.code?.startsWith('ERR_SQLITE')) throw err;
        result=failureCode(err);
      }
      db.prepare('UPDATE original_checks SET result=? WHERE checked=? AND qid=? AND url=?').run(result,today,qid,url);
      return result;
    }
  } finally { cache.close(); }
}
