import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {decodeHTML} from 'entities';
import {canonicalURL,googleNewsQuery} from '../discovery/aggregate.mjs';
import {timestamp} from '../discovery/items.mjs';
import {safeURL} from '../discovery/network.mjs';

const adapter=fileURLToPath(new URL('./gnews_adapter.py',import.meta.url));
const python=process.env.NEWS_GNEWS_PYTHON;
const clean=s=>decodeHTML(String(s||'')).replace(/\s+/g,' ').trim();
const key=({url,title,publisherDomain,publishedAt})=>JSON.stringify([url,title,publisherDomain,publishedAt]);

// The parser receives neither network credentials nor any endpoint to fetch.
// Network access and subprocess creation are denied inside the Linux worker.
export function decodeGNews(xml,school,pythonBin=python) {
  const env={PATH:'/usr/bin:/bin',LANG:'C.UTF-8'};
  if (process.platform==='win32') env.SystemRoot=process.env.SystemRoot;
  const run=spawnSync(pythonBin,['-I','-B',adapter],{
    input:JSON.stringify({xml,query:googleNewsQuery(school,{days:30})}),
    encoding:'utf8',env,timeout:10000,killSignal:'SIGKILL',maxBuffer:2<<20,windowsHide:true
  });
  if (run.error || run.status!==0) throw Error('parser-unavailable');
  const value=JSON.parse(run.stdout);
  if (value.version!=='0.8.6' || !Array.isArray(value.rows) || value.rows.length>100)
    throw Error('parser-incompatible');
  return value;
}

export function compareGNews(decoded,school,now,baseline) {
  const index=new Map();
  baseline.forEach((row,n)=>{
    const k=key(row);
    if (!index.has(k)) index.set(k,[]);
    index.get(k).push(n);
  });
  const metrics={entries:decoded.entries,returned:decoded.rows.length,blockedHead:decoded.blocked,
    badURL:0,badDate:0,stale:0,future:0,badTitle:0,eligible:0,owned:0,opaque:0,schoolLinks:0,
    shared:0,onlyPython:0,onlyNode:0};
  const links=[];
  for (const item of decoded.rows) {
    const url=canonicalURL(item.url,undefined,true);
    const date=timestamp(item.date);
    const title=clean(item.title);
    if (!url) {metrics.badURL++;continue;}
    if (!Number.isFinite(date)) {metrics.badDate++;continue;}
    if (date>now) {metrics.future++;continue;}
    if (now-date>30*86400000) {metrics.stale++;continue;}
    if (!title || title.length>1024) {metrics.badTitle++;continue;}
    metrics.eligible++;
    const source=safeURL(clean(item.origin));
    const publisherDomain=source?.hostname.replace(/^www\./,'')||'';
    const own=!!publisherDomain && school.owns('https://'+publisherDomain);
    if (own) metrics.owned++;
    if (new URL(url).hostname==='news.google.com') metrics.opaque++;
    else if (own && school.owns(url) && new URL(url).hostname.replace(/^www\./,'')===publisherDomain)
      metrics.schoolLinks++;
    const row={url,title,publishedAt:new Date(date).toISOString(),publisherDomain,publisher:clean(item.publisher)};
    const n=index.get(key(row))?.shift();
    if (n!==undefined) {
      metrics.shared++;
      links.push(n);
    }
  }
  metrics.onlyPython=metrics.eligible-metrics.shared;
  metrics.onlyNode=baseline.length-metrics.shared;
  return {metrics,links};
}

// Shadow two successful HTTP payloads per Beijing day. A shared candidate
// references the original row so verification, review and output are never doubled.
export function compareResponse(db,job,body,school,at,baseline,pythonBin=python) {
  const [day,provider,qid]=job;
  if (provider!=='google-rss') return;
  db.exec('CREATE TABLE IF NOT EXISTS gnews_runs(day TEXT,qid TEXT,at INTEGER,status TEXT,metrics TEXT,PRIMARY KEY(day,qid));'+
    'CREATE TABLE IF NOT EXISTS gnews_overlap(day TEXT,qid TEXT,n INTEGER,PRIMARY KEY(day,qid,n));');
  if (db.prepare('SELECT count(*) n FROM gnews_runs WHERE day=?').get(day).n>=2 ||
      db.prepare('SELECT 1 FROM gnews_runs WHERE day=? AND qid=?').get(day,qid)) return;
  let result;
  try { result=compareGNews(decodeGNews(body,school,pythonBin),school,at,baseline); }
  catch {
    db.prepare("INSERT INTO gnews_runs VALUES(?,?,?,'failed','{}')").run(day,qid,at);
    return;
  }
  db.exec('BEGIN IMMEDIATE');
  try {
    db.prepare("INSERT INTO gnews_runs VALUES(?,?,?,'ok',?)").run(day,qid,at,JSON.stringify(result.metrics));
    const insert=db.prepare('INSERT INTO gnews_overlap VALUES(?,?,?)');
    for (const n of result.links) insert.run(day,qid,n);
    db.exec('COMMIT');
  } catch (error) {
    if (db.isTransaction) db.exec('ROLLBACK');
    throw error;
  }
}
