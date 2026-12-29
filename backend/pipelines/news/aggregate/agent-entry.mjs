import {DatabaseSync} from 'node:sqlite';
import {lstatSync,readFileSync,realpathSync} from 'node:fs';
import {settings} from '../../../agents/news/model.mjs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {publishedIds} from './published.mjs';
import {release,schools} from '../discovery/catalog.mjs';
import {source,sha} from './agent-source.mjs';
import {inspectSource,approve,preview,translate,releaseOne} from './agent-release.mjs';

process.umask(0o077);
const h=fileURLToPath(new URL('../../../../',import.meta.url));
const a=process.env.NEWS_AGGREGATE_ROOT;
const state=join(a,'state'), priv=join(state,'agent-191');
const dir=process.env.NEWS_DATA_DIR || join(process.env.UNIRANK_DATA_ROOT,'news');
const p=join(state,'pilot.sqlite'), l=join(dir,'news.sqlite');
const [action,slot,...other]=process.argv.slice(2);
const admissible=['inspect','approve','title','summary','preview','release'];
function guard(ok) { if (!ok) throw Error('Unverified operator input'); }
function secure(path,privateOnly=true) {
  const s=lstatSync(path);
  guard(realpathSync(path)===path && s.uid===process.getuid() && !(s.mode&(privateOnly?0o077:0o022)));
  return path;
}
function read(name) { return readFileSync(secure(join(priv,name))); }
function open(path,readonly) {
  const db=new DatabaseSync(path,{readOnly:readonly});
  db.exec('PRAGMA busy_timeout=3000; PRAGMA temp_store=MEMORY');
  if (readonly) db.exec('PRAGMA query_only=ON');
  guard(db.prepare('PRAGMA journal_mode').get().journal_mode==='wal');
  return db;
}
async function run() {
  guard(admissible.includes(action) && !other.length && /^[1-4]$/.test(slot) &&
    fileURLToPath(import.meta.url)===join(h,'backend/pipelines/news/aggregate/agent-entry.mjs') &&
    process.env.NEWS_HOST==='1' && process.env.NEWS_ROSTER===join(a,'published.json') &&
    process.env.NEWS_DB===l);
  for (const path of [a,state,priv,p]) secure(path);
  secure(l,false);
  const cfg=JSON.parse(read('pins.json'));
  guard(process.execPath===cfg.node && process.env.TMPDIR===cfg.tmp && cfg.tmp &&
    cfg.authorization && Number.isSafeInteger(cfg.since) && cfg.since>0);
  const required=['pipelines/news/aggregate/agent-entry.mjs','pipelines/news/aggregate/agent-release.mjs',
    'pipelines/news/aggregate/agent-source.mjs','pipelines/news/translation-policy.mjs','agents/news/model.mjs',
    'pipelines/news/aggregate/published.mjs','pipelines/news/aggregate/roster.py','ranking/rosters/roster_client.py',
    'harness/client.mjs','harness/jobs.py','harness/gateway.py'];
  for (const name of required) guard(Object.hasOwn(cfg.files,'backend/'+name));
  for (const [name,expected] of Object.entries(cfg.files)) {
    guard(!name.split('/').includes('..') && name.startsWith('backend/'));
    guard(sha(readFileSync(secure(join(h,name),false)))===expected);
  }
  publishedIds(release,schools);
  const pin=cfg.items[Number(slot)-1];
  guard(pin && cfg.items.length===4 && new Set(cfg.items.map(i=>i.key)).size===4);
  const db=open(p,['inspect','preview'].includes(action)), live=open(l,['inspect','preview'].includes(action));
  const cache=['inspect','approve'].includes(action)?open(join(dir,'discovery.sqlite'),true):null;
  try {
    const ctx={db,live,options:settings(),authorization:cfg.authorization,since:cfg.since,
      actor:cfg.actor,sourceAgent:cfg.sourceAgent,finalAgent:cfg.finalAgent};
    const e=source(ctx,read('source.json'),pin,cache);
    if (action==='inspect') return inspectSource(ctx,e);
    if (action==='approve') return approve(ctx,e);
    if (action==='preview') return await preview(ctx,e);
    if (action==='release') {
      const raw=read('decision-'+slot+'.json');
      guard(sha(raw)===read('decision-'+slot+'.sha256').toString().trim());
      return await releaseOne(ctx,e,JSON.parse(raw));
    }
    return await translate(ctx,e,action);
  } finally { cache?.close(); live.close(); db.close(); }
}
try { console.log(JSON.stringify(await run())); }
catch (err) {
  const safe=/^[A-Za-z0-9 :_-]{1,88}$/.test(err.message);
  console.error(safe?err.message:'Operation stopped',err.code??'');
  process.exitCode=1;
}
