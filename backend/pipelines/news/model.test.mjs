import { pilot, beijingDay } from './aggregate/pilot.mjs';
import { admitCandidate, initLive } from './aggregate/publication.mjs';
import { inspectSource, approve, preview, translate, releaseOne, hash } from './aggregate/agent-release.mjs';
import test from 'node:test';
import { gateway } from './discovery/gateway.fixture.mjs';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, realpathSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { openStore } from '../../api/news/store.mjs';
import { runModel } from '../../harness/client.mjs';
import { requireDispatch } from '../../agents/news/model.mjs';
import { translateNext, translateSummaries } from './translate.mjs';
import { resumeQueued, resumeTranslation, approvePreview, translateBatch, recoverInterrupted } from './translation-ledger.mjs';
import { discoverBatch, recheckCached } from './discovery/discover.mjs';
import { openState } from './discovery/state.mjs';

const qid = 'Q49112';
const article = {title:'Library opens', language:'en', publishedAt:'2026-12-17T10:00:00Z',
  source:'Example', sourceType:'official', url:'https://example.org/library'};
const title = {zh:'图书馆开馆',ja:'図書館が開館'};
const excerpt = 'The library is open to all students.';

function fixture(t) {
  const root = realpathSync(mkdtempSync(join(tmpdir(),'news-harness-')));
  const dbPath = join(root,'news.sqlite');
  const store = openStore(dbPath,new Set([qid]));
  const db = new DatabaseSync(dbPath);
  const state = openState(dbPath);
  t.after(()=>{ state.close(); db.close(); store.close(); rmSync(root,{recursive:true}); });
  return {root,dbPath,store,db,state};
}

test('live news requires a pinned index identity before scheduling', t => {
  const {root,dbPath} = fixture(t);
  const prior = process.env;
  process.env = {...prior,UNIRANK_MODEL_INDEX:join(root,'index.sqlite')};
  delete process.env.UNIRANK_MODEL_INDEX_ID;
  try {
    assert.throws(()=>requireDispatch({live:true,root,dbPath,python:'python',pool:dbPath}),{category:'gateway-config'});
  } finally { process.env = prior; }
});

async function withoutIndex(root, operation) {
  const prior = process.env;
  process.env = {...prior,UNIRANK_MODEL_INDEX:join(root,'missing.sqlite')};
  try { await operation(); } finally { process.env = prior; }
}

test('manual recovery verifies settlement again before approval', async t => {
  const {root,dbPath,store,db} = fixture(t);
  const {options,lanes,posts,settle} = await gateway(t,root,dbPath,[title]);
  store.ingest(qid,[article]);
  const key = [qid,article.title,'en'];
  const jobs = [{key,targets:['ja','zh']}];
  await assert.rejects(translateBatch(db,'title',jobs,lanes('title'),1,'recover'),{category:'awaiting-settlement'});
  const row=db.prepare('SELECT * FROM translation_calls JOIN translation_turns ON call=id').get();
  await settle(row.task,row.receipt);
  const previews=await resumeTranslation(db,row.id,jobs,options);
  const accept=async (target,item)=>approvePreview(db,'title',key,target,item,{options});
  await withoutIndex(root,()=>assert.rejects(accept('ja',previews[0])));
  assert.equal(store.list(qid).items[0].translations,undefined);
  await assert.rejects(accept('ja',{...previews[0],text:'改変'}));
  await accept('ja',previews[0]);
  assert.equal(store.list(qid).items[0].translations.ja.title,title.ja);
  await assert.rejects(accept('ja',previews[0]));
  store.ingest(qid,[{...article,title:'Changed'}]);
  await assert.rejects(accept('zh',previews[1]));
  assert.equal(posts.length,1);
});

test('interrupted dispatches cannot be reclaimed or billed through recovery', async t => {
  const {store,db} = fixture(t);
  store.ingest(qid,[article]);
  recoverInterrupted(db);
  db.exec("INSERT INTO translation_calls(id,kind,mode,started) VALUES('old','title','auto',1)");
  db.exec("INSERT INTO translation_results(call,job,state) VALUES('old','old-job','running')");
  db.exec("INSERT INTO translation_calls(id,kind,mode,started) VALUES('unknown','title','auto',0),('manual','title','agent191',1)");
  db.exec("INSERT INTO translation_results(call,job,state) VALUES('unknown','unknown-job','running')");
  recoverInterrupted(db);
  assert.equal(db.prepare("SELECT count(*) n FROM translation_results WHERE state='review'").get().n,2);
  assert.equal(db.prepare("SELECT finished FROM translation_calls WHERE id='manual'").get().finished,null);
  const key = [qid,article.title,'en'];
  await assert.rejects(translateBatch(db,'title',[{key,targets:['zh']}],async ()=>{
    throw Error('timeout');
  }),/timeout/);
  await assert.rejects(translateBatch(db,'title',[{key,targets:['zh']}],assert.fail,1,'recover'),/reconciliation/);
});

test('withdrawal during settlement keeps the approved translation queue closed', async t => {
  const {store,db} = fixture(t);
  store.ingest(qid,[article]);
  const jobs = [{key:[qid,article.title,'en'],targets:['zh']}];
  await assert.rejects(translateBatch(db,'title',jobs,(_prompt,_kind,observe)=>{
    observe({started:true,sent:true});
    throw Object.assign(Error('waiting'),{category:'awaiting-settlement'});
  },1),/waiting/);
  store.ingest(qid,[{...article,title:'Replacement'}]);
  assert.equal(await resumeQueued(db,{},61001),'deferred');
  assert.equal(await resumeQueued(db,{},999999),'idle');
  assert.equal(db.prepare('SELECT reason FROM translation_results').get().reason,'stale');
  assert.equal(db.prepare('SELECT count(*) n FROM news_titles').get().n,0);
});

test('legacy discovery freezes before sending and remains frozen across reentry', async t => {
  const {root,dbPath,state,db} = fixture(t);
  const {options,lanes,posts} = await gateway(t,root,dbPath,[]);
  state.update(qid,()=>({phase:'model',model:'historical'}));
  const load = async url => url.endsWith('robots.txt') ? '' : '<link type="application/rss+xml" href="/old/news/feed/" />';
  const discover = now => discoverBatch([qid],{state,load,now,infer:lanes('discovery')});
  const [first] = await discover(Date.now());
  assert.equal(first.reason,'execution_unknown');
  const {task,legacy} = db.prepare('SELECT task,legacy FROM discovery_turns').get();
  assert.ok(legacy);
  assert.equal((await runModel({key:task},{...options,action:'lookup'})).state,'execution_unknown');
  await discover(first.nextRetry);
  assert.equal(db.prepare('SELECT count(*) n FROM discovery_turns WHERE legacy=?').get(legacy).n,2);
  assert.equal(posts.length,0);
});

test('a dropped response freezes both automatic and manual translation reentry', async t => {
  const {root,dbPath,store,db} = fixture(t);
  const {posts,lanes} = await gateway(t,root,dbPath,[null]);
  const story = {...article,title:'New reading room'};
  store.ingest(qid,[story]);
  await assert.rejects(translateNext(db,lanes('title')),{category:'execution_unknown'});
  recoverInterrupted(db);
  assert.equal(await translateNext(db,lanes('title')),'idle');
  const jobs=[{key:[qid,story.title,'en'],targets:['zh']}];
  await assert.rejects(translateBatch(db,'title',jobs,lanes('title'),1,'recover'),/reconciliation/);
  assert.equal(posts.length,1);
  assert.equal(store.list(qid).items[0].translations,undefined);
});

test('real streaming turns settle once and recover titles, summaries and discovery without resending', async t => {
  const {root,dbPath,store,db,state} = fixture(t);
  const {options,lanes,posts,settle} = await gateway(t,root,dbPath,[title,{zh:'图书馆向全体学生开放。'},{picks:[]}]);
  store.ingest(qid,[article]);
  for (const [kind,fn,key,targets] of [
    ['title',translateNext,[qid,article.title,'en'],['zh','ja']],
    ['summary',translateSummaries,[qid,excerpt,'en'],['zh']],
  ]) {
    if (kind==='summary') db.prepare('INSERT INTO news_details VALUES(?,?,?,?,?,0)').run(qid,article.url,article.title,excerpt,null);
    await assert.rejects(fn(db,lanes(kind)),{category:'awaiting-settlement'});
    const row = db.prepare('SELECT * FROM translation_calls JOIN translation_turns ON call=id WHERE kind=?').get(kind);
    assert.deepEqual([row.started,row.sent,row.input,row.output],[1,1,10,4]);
    assert.equal(await resumeQueued(db,options,Date.now()+61000),'deferred');
    assert.equal(db.prepare('SELECT count(*) n FROM '+(kind==='title'?'news_titles':'news_summaries')).get().n,0);
    await settle(row.task,row.receipt);
    const jobs = [{key,targets}];
    recoverInterrupted(db);
    const later = Date.now()+362000;
    assert.equal(await resumeQueued(db,options,later),'saved');
    assert.equal(await resumeQueued(db,options,later),'idle');
    assert.equal(await resumeTranslation(db,row.id,jobs,options),'deferred');
  }
  const item = store.list(qid).items[0];
  assert.equal(item.translations.ja.title,title.ja);
  assert.equal(item.summaryTranslations.zh.summary,'图书馆向全体学生开放。');

  const load = async url => url.endsWith('robots.txt') ? '' : '<link type="application/rss+xml" href="/news/feed/" />';
  const discover = now => discoverBatch([qid],{state,load,now,infer:lanes('discovery')});
  const [first] = await discover(Date.now());
  assert.equal(first.reason,'awaiting-settlement');
  const {task} = db.prepare('SELECT task FROM discovery_turns').get();
  const receipt = await runModel({key:task},{...options,action:'lookup'});
  assert.equal(receipt.settled,false);
  const [held] = await discover(first.nextRetry);
  assert.equal(held.reason,'awaiting-settlement');
  assert.equal(state.read(qid).active,undefined);
  await settle(task,receipt.requestIds[0]);
  assert.equal((await discover(held.nextRetry))[0].status,'quarantined');
  assert.equal(posts.length,3);
  assert.ok(posts.every(p=>p.stream && !p.tools));
});

test('an offline recheck cannot activate a ranked feed after its shared proof disappears', async t => {
  const {root,dbPath,state,db} = fixture(t);
  const {options,lanes,posts,settle} = await gateway(t,root,dbPath,[{picks:[{id:1,kind:'feed'}]}]);
  const home='https://yale.edu/', feed=home+'news/archive/feed/';
  const pages=new Map([[home,'<link type="application/rss+xml" href="/news/archive/feed/" />'],
    [home+'robots.txt','User-agent: *\nAllow: /'],[feed,'<rss><channel></channel></rss>']]);
  const load=async url=>pages.get(url) ?? '';
  const discover=now=>discoverBatch([qid],{state,load,now,infer:lanes('discovery')});
  const [first]=await discover(Date.now());
  const {task}=db.prepare('SELECT task FROM discovery_turns').get();
  const receipt=await runModel({key:task},{...options,action:'lookup'});
  await settle(task,receipt.requestIds[0]);
  const now=first.nextRetry;
  assert.equal((await discover(now))[0].reason,'insufficient-evidence');
  const date=new Date(now-86400000).toISOString();
  const items=['Research on fish','Research on plants'].map((headline,i)=>{
    const url=home+'news/paper-'+i;
    pages.set(url,'<html lang="en"><link rel="canonical" href="'+url+'"><meta property="article:published_time" content="'+date+
      '"><meta property="og:title" content="'+headline+'"><h1>'+headline+'</h1></html>');
    return '<item><title>'+headline+'</title><link>'+url+'</link><pubDate>'+date+'</pubDate></item>';
  });
  pages.set(feed,'<rss><channel>'+items.join('')+'</channel></rss>');
  for (const [url,body] of pages) state.remember(url,body);
  const ranked = state.read(qid);
  const {event} = db.prepare('SELECT id AS event FROM discovery_events WHERE startedAt=?').get(now);
  const unchanged = async () => {
    const before = state.read(qid);
    assert.equal(await recheckCached(state,qid,now+1,options),false);
    assert.deepEqual(state.read(qid),before);
  };
  assert.equal(ranked.active,undefined);
  await withoutIndex(root,unchanged);
  const pending = recheckCached(state,qid,now+1,options);
  db.prepare('DELETE FROM discovery_turns WHERE event=?').run(event);
  assert.equal(await pending,false);
  assert.deepEqual(state.read(qid),ranked);
  await unchanged();
  db.prepare('INSERT INTO discovery_turns(event,qid,task) VALUES(?,?,?)').run(event,qid,task);
  db.prepare('UPDATE discovery_events SET qid=? WHERE id=?').run('Q13371',event);
  await unchanged();
  db.prepare('UPDATE discovery_events SET qid=? WHERE id=?').run(qid,event);
  db.prepare('UPDATE discovery_events SET startedAt=? WHERE id=?').run(now-1,event);
  await unchanged();
  db.prepare('UPDATE discovery_events SET startedAt=? WHERE id=?').run(now,event);
  const duplicate = db.prepare("INSERT INTO discovery_events(qid,startedAt,status,phase) VALUES(?,?,'quarantined','evidence')")
    .run(qid,now);
  await unchanged();
  db.prepare('DELETE FROM discovery_events WHERE id=?').run(duplicate.lastInsertRowid);
  state.update(qid,()=>({candidates:[{...ranked.candidates[0],label:'Changed'}]}));
  await unchanged();
  state.update(qid,()=>ranked);
  assert.equal(await recheckCached(state,qid,now+2,options),true);
  assert.equal(posts.length,1);
});

test('independent source and final approval bind a single trilingual release', async t => {
  const {root,dbPath,store,db:live} = fixture(t);
  const path = join(root,'pilot.sqlite');
  const now = Date.now(), since = Math.floor(now/1000)-1;
  initLive(live,since*1000);
  await pilot({path,live:dbPath,now:()=>now,wait:async()=>{},
    fetchText:async url=>url.endsWith('robots.txt')?'User-agent: *\nAllow: /':'{"articles":[]}'});
  const db = new DatabaseSync(path);
  try {
    const {options,posts,settle} = await gateway(t,root,dbPath,[title,{zh:'图书馆向全体学生开放。',ja:'全学生が図書館を利用できます。'}]);
    const ctx = {db,live,options,since,authorization:'test',sourceAgent:'dispatch:ctx_abc',finalAgent:'reviewer'};
    const story = {...article, publishedAt:new Date(now-60000).toISOString(), url:'https://news.yale.edu/library'};
    const provider='google-rss',day=beijingDay(now),published=Date.parse(story.publishedAt);
    const pointer = JSON.stringify({publisherDomain:'news.yale.edu',publishedAt:story.publishedAt,url:'https://news.google.com/rss/item'});
    db.prepare("INSERT INTO candidates VALUES(?,?,?,0,?,'raw',NULL,NULL)").run(day,provider,qid,pointer);
    const key=admitCandidate(db,[day,provider,qid],0,story,now);
    const {fingerprint}=db.prepare('SELECT fingerprint FROM aggregate_items').get();
    db.exec('CREATE TABLE original_matches(day,qid,n,url,published,reason,at); CREATE TABLE original_checks(day,qid,n,url,published,result,at)');
    db.prepare("INSERT INTO original_matches VALUES(?,?,0,?,?,'matched',?)").run(day,qid,story.url,published,now-2);
    db.prepare("INSERT INTO original_checks VALUES(?,?,0,?,?,'pending',?)").run(day,qid,story.url,published,now-1);
    const source = {authorization:'test',agent:ctx.sourceAgent,verdict:'approved',key,fingerprint,qid,url:story.url,
      sourceDigest:hash(pointer),manifest:hash('manifest'),reviewed:since+1,summary:excerpt};
    assert.throws(()=>inspectSource(ctx,{...source,url:'https://example.org/'}));
    assert.equal(inspectSource(ctx,source),'eligible');
    assert.equal(approve(ctx,source),'approved');
    assert.equal(approve(ctx,source),'already-approved');
    await assert.rejects(translate(ctx,{...source,summary:'An altered summary with different evidence.'},'title'));
    assert.equal(posts.length,0);
    for (const kind of ['title','summary']) {
      await assert.rejects(translate(ctx,source,kind),/reconcile/);
      const row=live.prepare('SELECT * FROM translation_calls JOIN translation_turns ON call=id WHERE kind=?').get(kind);
      await assert.rejects(async()=>preview(ctx,source),/Missing draft/);
      assert.deepEqual(store.list(qid).items,[]);
      if (kind==='title') {
        await assert.rejects(translate(ctx,source,'summary'));
        assert.equal(posts.length,1);
        assert.equal(live.prepare("SELECT count(*) n FROM translation_calls WHERE kind='summary'").get().n,0);
      }
      await settle(row.task,row.receipt);
      assert.equal(await translate(ctx,source,kind),'staged');
      assert.equal(await translate(ctx,source,kind),'already-staged');
    }
    assert.equal(posts.length,2);
    const draft=await preview(ctx,source);
    assert.deepEqual(store.list(qid).items,[]);
    const decision={verdict:'approved',reviewer:ctx.finalAgent,key,draft:draft.draft,
      authorization:'test',record:hash('decision'),reviewed:Math.floor(Date.now()/1000)};
    await withoutIndex(root,async()=>{
      await assert.rejects(async()=>preview(ctx,source));
      await assert.rejects(async()=>releaseOne(ctx,source,decision));
    });
    await assert.rejects(async()=>releaseOne(ctx,source,{...decision,reviewer:ctx.sourceAgent}));
    await assert.rejects(async()=>releaseOne(ctx,source,{...decision,draft:hash('tampered')}));
    assert.deepEqual(store.list(qid).items,[]);
    const at=await releaseOne(ctx,source,decision);
    assert.equal(await releaseOne(ctx,source,decision),at);
    assert.equal(posts.length,2);
    assert.equal(store.list(qid).items[0].translations.zh.title,title.zh);
    assert.equal(live.prepare('SELECT count(*) n FROM aggregate_publications').get().n,1);
  } finally { db.close(); }
});
