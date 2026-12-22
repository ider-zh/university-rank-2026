import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { mkdtempSync, writeFileSync, renameSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

const digest = s => createHash('sha256').update(s).digest('hex');
const make = (ids, release = 'catalog-20261222T000001Z') => {
  const universities = ids.map(id => ({
    id, names:{en:'University of Example ' + id, zh:'示范大学'}, countryCode:'US', website:'https://' + id.toLowerCase() + '.edu/',
  }));
  const data = { schemaVersion:1, sourceSnapshot:'20251201', ruleVersion:'higher-education-v2', release, universities,
    qualityPassedCount:ids.length, topCount:Math.min(1000,ids.length), topDigest:digest(ids.slice(0,1000).join('\n')),
    qidDigest:digest([...ids].sort().join('\n')) };
  return JSON.stringify({...data, sha256:digest(JSON.stringify(data))});
};

test('private roster drives the API, discovery, collection and measured queue across releases', async t => {
  const dir = mkdtempSync(join(tmpdir(),'roster-'));
  const file = join(dir,'roster.json');
  const put = value => { writeFileSync(file+'.tmp',value); renameSync(file+'.tmp', file); };
  const ids = Array.from({length:1008},(_,i) => 'Q' + (90000000 + i));
  process.env.NEWS_ROSTER = file;
  process.env.NEWS_QIDS = 'Q999';
  process.env.NEWS_STATE_DB = join(dir,'discovery.sqlite');
  process.env.NEWS_DB = join(dir,'news.sqlite');
  put(make(ids));
  const catalog = await import('../scripts/news/catalog.mjs');
  const { openState } = await import('../scripts/news/state.mjs');
  const { openStore } = await import('../backend/news/store.mjs');
  const { discoveryPlan,publishPlan, modelQueue } = await import('../backend/news/translate.mjs');
  const { discoverBatch,allowedModel } = await import('../scripts/news/discover.mjs');
  const { collectNews } = await import('../scripts/news/collect.mjs');
  const { tokenUsage } = await import('../backend/news/opencode.mjs');
  const state = openState();
  const store = openStore();
  const db = new DatabaseSync(process.env.NEWS_STATE_DB,{readOnly:true});
  t.after(()=> { state.close(); store.close(); db.close(); rmSync(dir,{recursive:true,force:true}); });
  const now = Date.now();
  assert.equal(store.has(ids[1007]),true);
  assert.equal(store.has('Q999'),false);
  assert.equal(catalog.identity(ids[1007]).host,'q90001007.edu');
  state.update(ids[0],()=>({active:{url:'https://q90000000.edu/news/'}, attemptedAt:now-1}));
  state.update(ids[1],()=>({attemptedAt:now-1,nextRetry:now+86400000,failures:4}));
  state.update(ids[2],()=>({attemptedAt:now-2}));
  const future = 'catalog-20261223T000001Z';
  for (const bad of ['', 'null', '{}', make([],future), make([...ids,ids[0]],future),
    make(ids,future).replace('Example','Tampered'), make(ids,'catalog-20260101T000001Z')]) {
    put(bad);
    assert.equal(catalog.reloadRoster(),false);
    assert.equal(catalog.schools.size,1008);
  }
  const added = 'Q123456789';
  put(make([added,...ids.slice(0,-1)],future));
  assert.equal(store.has(added),true);
  assert.equal(store.has(ids.at(-1)),false);
  assert.deepEqual(await collectNews(ids.at(-1),{load:assert.fail}),[]);
  assert.deepEqual(await discoverBatch([ids.at(-1)],{state,load:assert.fail}),[]);
  assert.equal(state.read(ids[0]).active.url,'https://q90000000.edu/news/');
  assert.equal(state.read(ids[1]).failures,4);
  const preview = publishPlan(state,8,now);
  assert.deepEqual(preview.slice(0,3),[added,ids[2],ids[3]]);
  const query = sql => db.prepare(sql).all().map(r=>({...r}));
  assert.deepEqual(query('SELECT qid FROM discovery_queue ORDER BY position').map(r=>r.qid),preview.slice(0,3));
  assert.deepEqual(query('SELECT total,attempted,active,ready,deferred,running FROM discovery_coverage'),
    [{total:1008,attempted:3,active:1,ready:1006,deferred:1,running:0}]);
  assert.equal(query('SELECT count(*) n FROM discovery_roster')[0].n,1008);
  assert.equal(query('SELECT qid FROM discovery_roster').some(r=>r.qid===ids.at(-1)),false);
  const load = async url => url.endsWith('robots.txt') ? '' : '<link type="application/rss+xml" href="/news/feed/" />';
  const usage = tokenUsage(JSON.stringify({type:'step_finish',part:{tokens:{input:123,output:21}}}));
  assert.deepEqual(usage,{input:123,output:21});
  assert.equal(tokenUsage('{"type":"step_finish","part":{}}'),undefined);
  const lanes = modelQueue(async (prompt,kind,observe) => {
    assert.equal(kind,'discovery');
    observe({started:true}); observe(usage);
    assert.deepEqual(query('SELECT status,phase,calls FROM discovery_events'),[{status:'running',phase:'model',calls:1}]);
    return {model:allowedModel,value:{picks:[]}};
  },undefined,()=>{});
  const job = discoverBatch([added],{state,load,openCodeJSON:lanes('discovery')});
  assert.equal(publishPlan(state,9,now)[0],ids[2]);
  const [out] = await job;
  assert.equal(out.status,'quarantined');
  assert.deepEqual(query('SELECT qid,calls,inputTokens,outputTokens FROM discovery_events WHERE finishedAt IS NOT NULL'),
    [{qid:added,calls:1,inputTokens:123,outputTokens:21}]);
  assert.equal(discoveryPlan(state,Date.now()).counts.deferred,2);
  assert.ok(!JSON.stringify(query('SELECT * FROM discovery_events')).match(/https|prompt|leaseToken/));
  state.update(ids[3],()=>({leaseToken:'private',startedAt:now-1000,leaseUntil:now-1}));
  publishPlan(state,10,now);
  assert.equal(query('SELECT status FROM discovery_events ORDER BY id DESC')[0].status,'interrupted');
  writeFileSync(join(dir,'roster.previous.json'), make(ids));
  put('{}');
  const cold = await import('../scripts/news/catalog.mjs?cold-start');
  assert.equal(cold.release,'catalog-20261222T000001Z');
});
