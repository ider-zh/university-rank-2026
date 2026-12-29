import { googleNewsRSSURL } from '../discovery/aggregate.mjs';

export const GLOBAL_GAP = 30_000;
export const DOC_GAP = 90_000;
// Set once per reviewed release. Every HTTP attempt shares this allowance.
export function httpDailyLimit(ids) {
  if (!Array.isArray(ids) || !ids.length || ids.some(q=>typeof q!=='string'||!/^Q[1-9]\d*$/.test(q))
      || new Set(ids).size!==ids.length) throw Error('Invalid published QIDs');
  return 2*ids.length;
}
export const DOC = 'api.gdeltproject.org';
export const RSS = 'news.google.com';
export const beijingDay = now => new Date(now + 8 * 3600000).toISOString().slice(0,10);
const nextDay = now => Date.parse(beijingDay(now)+'T00:00:00+08:00')+86400000;

export function rssURL(school) {
  return googleNewsRSSURL(school,{days:30});
}

// Authorize just the URL built from the verified identity. Caller uses a GET
// transport with no redirect following. No opaque article link is fetched.
export function isRSSSearch(url,kind,provider,school,method='GET') {
  return method==='GET' && kind==='query' && provider==='google-rss' &&
    !!school && url===rssURL(school) && new URL(url).origin==='https://news.google.com' &&
    new URL(url).pathname==='/rss/search';
}

export function initializeDispatch(db,ids) {
  const limit=httpDailyLimit(ids);
  db.exec('CREATE TABLE IF NOT EXISTS rss_rotation(qid TEXT PRIMARY KEY,turn INTEGER NOT NULL UNIQUE);'+
    'CREATE TABLE IF NOT EXISTS dispatcher(id INTEGER PRIMARY KEY CHECK(id=1),mode TEXT,provider TEXT,due INTEGER,busy INTEGER);'+
    'CREATE INDEX IF NOT EXISTS per_day_requests ON requests(day,provider,kind,qid);');
  const queue = new Set(db.prepare('SELECT qid FROM rss_rotation').all().map(r=>r.qid));
  if (!queue.size) {
    db.exec('BEGIN IMMEDIATE');
    const insert=db.prepare('INSERT INTO rss_rotation VALUES(?,?)');
    ids.forEach((id,n)=>insert.run(id,n));
    db.exec('COMMIT');
  } else if (ids.length!==queue.size || ids.some(qid=>!queue.has(qid))) {
    throw Error('RSS queue differs from reviewed catalog');
  }
  return limit;
}

export function remainingHttp(db,at,limit) {
  if (!Number.isSafeInteger(limit) || limit<2) throw Error('Missing published HTTP budget');
  return limit-db.prepare('SELECT count(*) n FROM requests WHERE day=?').get(beijingDay(at)).n;
}

export function budgetDue(db,at,limit) {
  return remainingHttp(db,at,limit)<=0 ? nextDay(at) : 0;
}

export function dispatchPlan(db,at,mode='off',limit) {
  const day=beijingDay(at);
  const schedule=db.prepare('SELECT pause_until FROM schedule').get();
  const last=db.prepare("SELECT provider FROM requests WHERE kind='query' ORDER BY rowid DESC LIMIT 1").get();
  const global=db.prepare('SELECT max(at) at FROM hosts').get().at;
  const exhaustedUntil=budgetDue(db,at,limit);
  const floor=Math.max(at,global ? global+GLOBAL_GAP : 0);
  const providers=mode==='probe' ? ['google-rss'] : mode==='rolling' ?
    (last?.provider==='gdelt' ? ['google-rss','gdelt'] : ['gdelt','google-rss']) : ['gdelt'];
  const choices=providers.map(provider=>{
    const rss=provider==='google-rss';
    const host=db.prepare('SELECT at,backoff FROM hosts WHERE host=?').get(rss ? RSS : DOC);
    const table=rss?'rss_rotation':'rotation';
    // Old Google query keys prevent replays. Rule checks consume HTTP only.
    const row=db.prepare("SELECT r.qid FROM "+table+" r WHERE "+
      (mode==='probe' ? "r.qid='Q13371' AND " : '')+
      (rss ? "NOT EXISTS (SELECT 1 FROM requests WHERE day=:day AND provider IN ('google','google-rss') AND kind='query' AND qid=r.qid) AND " :
        "NOT EXISTS (SELECT 1 FROM requests WHERE day=:day AND provider=:provider AND kind='query' AND qid=r.qid) AND ")+
      "NOT EXISTS (SELECT 1 FROM jobs WHERE day=:day AND provider=:provider AND qid=r.qid) ORDER BY turn LIMIT 1")
      .get({day,provider});
    const blocked=Math.max(host?.backoff||0,rss?0:schedule.pause_until,row?0:nextDay(at),exhaustedUntil);
    const sourceDue=!rss && host ? host.at+DOC_GAP : 0;
    return {provider,table,qid:row?.qid,due:Math.max(floor,blocked,sourceDue),blocked};
  });
  return choices.sort((a,b)=>a.due-b.due)[0];
}
