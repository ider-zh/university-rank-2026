import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { openStore } from '../backend/news/store.mjs';
import { modelQueue, discoveryOrder, translateNext } from '../backend/news/translate.mjs';
import { claimSlot, decodeEvents, model, openCodeJSON } from '../backend/news/opencode.mjs';

const qid = 'Q49112';
const item = {
  title: 'University opens a library', language: 'en', publishedAt: '2026-12-17T10:00:00Z',
  source: 'Example', sourceType: 'official', url: 'https://example.org/1',
};

test('batch alignment and restarts protect existing translations and retry failed rows individually', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'news-batch-'));
  const path = join(dir, 'batch.sqlite');
  const store = openStore(path, new Set([qid]));
  const db = new DatabaseSync(path);
  t.after(() => { db.close(); store.close(); rmSync(dir, { recursive: true }); });
  store.ingest(qid, [item, {...item,title:'A second article',url:item.url+'2'}]);
  const wrongLength = { model, value: {items:[{zh:'错误数据',ja:'誤ったデータ'}]} };
  assert.equal(await translateNext(db, () => wrongLength, 1), 'deferred');
  assert.equal(await translateNext(db, assert.fail, 2), 'idle');
  const inference = prompt => {
    assert.equal(prompt.includes(item.title) && prompt.includes('A second article'), false);
    return {model,value:{zh:'文章标题',ja:'記事の見出し'}};
  };
  assert.equal(await translateNext(db, inference, 601000), 'saved');
  assert.equal(await translateNext(db, inference, 602000), 'saved');
  assert.equal(await translateNext(db, assert.fail, 603000), 'idle');
  for (const row of store.list(qid).items) assert.equal(row.translations.zh.title, '文章标题');
});

test('public titles deduplicate, persist, retry missing languages and never follow a changed headline', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'news-titles-'));
  const path = join(dir, 'db.sqlite');
  let store = openStore(path, new Set([qid]));
  const db = new DatabaseSync(path);
  t.after(() => { db.close(); store.close(); rmSync(dir, { recursive: true }); });
  store.ingest(qid, [item], {pending: true});
  assert.equal(await translateNext(db, assert.fail), 'idle');
  store.review(qid, item.url, 'approved');
  store.ingest(qid, [{...item, url: item.url + '2'}]);
  await assert.rejects(translateNext(db, () => ({model:'opencode/other-free', value:{}})), /Unapproved/);
  assert.equal(await translateNext(db, prompt => {
    assert.ok(prompt.includes(item.title));
    assert.ok(!prompt.includes('example.org') && !prompt.includes('Q49112'));
    return {model, value:{zh:'大学图书馆开馆', ja:'<html>', en:'changed'}};
  }, 10), 'saved');
  assert.equal(await translateNext(db, assert.fail, 11), 'idle');
  store.close();
  store = openStore(path, new Set([qid]));
  assert.equal(await translateNext(db, prompt => {
    assert.ok(prompt.includes('"targets":["ja"]'));
    return {model, value:{zh:'禁止覆盖',ja:'大学の図書館が開館'}};
  }, 700000), 'saved');
  for (const row of store.list(qid).items) {
    assert.equal(row.title, item.title);
    assert.equal(row.translations.zh.title, '大学图书馆开馆');
    assert.equal(row.translations.zh.language, 'zh-Hans');
    assert.equal(row.translations.ja.source, 'machine');
    assert.equal(row.translations.ja.model, 'newapi/qwen4-35b-a3b');
    assert.equal(row.translations.en, undefined);
  }
  assert.equal(await translateNext(db, assert.fail), 'idle');
  store.ingest(qid, [{...item, title:'New headline'}]);
  assert.equal(store.list(qid).items.find(i => i.title === 'New headline').translations, undefined);
  await assert.rejects(translateNext(db, () => { throw Error('offline'); }), /offline/);
  assert.equal(db.prepare('SELECT count(*) AS n FROM news_titles').get().n, 2);
});

test('reject incomplete, billed, tool or error events and honor the shared persisted lease', async t => {
  const text = JSON.stringify({type:'text',part:{text:'{"picks":[]}'}}) + '\n';
  const end = JSON.stringify({type:'step_finish',part:{reason:'stop',cost:0}});
  assert.deepEqual(decodeEvents(text + end), {picks:[]});
  for (const output of [text, text + end.replace(':0', ':1'), text + '{"type":"tool_use"}\n' + end,
    text + '{"type":"error"}\n' + end]) assert.throws(() => decodeEvents(output));
  const dir = mkdtempSync(join(tmpdir(), 'news-lock-'));
  const prev = process.env.NEWS_DB;
  process.env.NEWS_DB = join(dir, 'db.sqlite');
  t.after(() => {
    if (prev) process.env.NEWS_DB = prev; else delete process.env.NEWS_DB;
    rmSync(dir, { recursive: true });
  });
  const db = new DatabaseSync(process.env.NEWS_DB);
  db.exec('CREATE TABLE news_local_inference(id INTEGER PRIMARY KEY,next INTEGER,failures INTEGER);' +
    'INSERT INTO news_local_inference VALUES(1,9999999999999,0)');
  db.close();
  await assert.rejects(openCodeJSON('test'), /Cooldown/);
});

test('model calls are serial and alternate fairly through a busy lease and a gateway failure', async () => {
  const seen = [], logs = [];
  let active = 0;
  const submit = modelQueue(async job => {
    assert.equal(++active,1);
    seen.push(job);
    await Promise.resolve();
    --active;
    if (seen.length===1) throw Object.assign(Error('Cooldown'), {category:'model-lease',retryAfterMs:100});
    if (job==='private-title') throw Object.assign(Error('private text'), {category:'gateway-429'});
    return job;
  }, async()=>{}, (...args)=>logs.push(args));
  const done = await Promise.allSettled([submit('discovery')('a'), submit('discovery')('b'),
    submit('title')('private-title'),submit('summary')('s')]);
  assert.deepEqual(seen,['a','a','private-title','b','s']);
  assert.deepEqual(done.map(x=>x.status),['fulfilled','fulfilled','rejected','fulfilled']);
  assert.doesNotMatch(JSON.stringify(logs),/private/);
  assert.match(JSON.stringify(logs),/gateway-429/);
});

test('diagnostics distinguish gateway, CLI, JSON and shape without echoing remote messages', () => {
  const end = JSON.stringify({type:'step_finish',part:{reason:'stop',cost:0}});
  const reply = text => JSON.stringify({type:'text',part:{text}})+'\n'+end;
  for (const [stdout,category] of [
    ['bad','cli-events-json'], [reply('private text'),'model-json'], [reply('[]'),'model-shape'],
    [JSON.stringify({type:'error',error:{data:{statusCode:503,message:'private text'}}}),'gateway-503']]) {
    assert.throws(()=>decodeEvents(stdout),{category,message:category});
  }
});

test('untested schools precede retries, with an explicit retry turn and no leased/blocked work', () => {
  const previous = 'Q49114';
  const state = {read:id=>id===previous?{attemptedAt:10}:id==='Q49088'?{leaseUntil:40}:id==='Q7842'?{nextRetry:40}:{}};
  const ordered = discoveryOrder(state,20);
  assert.equal(ordered.at(-1),previous);
  assert.equal(discoveryOrder(state,20,true)[0],previous);
  assert.ok(!ordered.includes('Q49088')&&!ordered.includes('Q7842'));
});

test('a timed-out batch retries individual headlines after one minute', async t=>{
  const dir=mkdtempSync(join(tmpdir(),'news-timeout-'));
  const path=join(dir,'news.sqlite');
  const store=openStore(path,new Set([qid]));
  const db=new DatabaseSync(path);
  t.after(()=>{db.close();store.close();rmSync(dir,{recursive:true});});
  store.ingest(qid,[item,{...item,title:'A second article',url:item.url+'2'}]);
  await assert.rejects(translateNext(db,()=>{
    throw Object.assign(Error('timeout'),{category:'cli-timeout-generation'});
  },1),/timeout/);
  assert.equal(await translateNext(db,assert.fail,59000),'idle');
  assert.equal(await translateNext(db,prompt=>{
    assert.ok(!prompt.includes(item.title)||!prompt.includes('A second article'));
    return {model,value:{zh:'新图书馆开放',ja:'新しい図書館が開館'}};
  },61000),'saved');
});

test('eight leases include vision and expire independently', t => {
  const db = new DatabaseSync(':memory:');
  t.after(() => db.close());
  const old = claimSlot(db, 'vision', 0);
  for (let i=0;i<7;i++) assert.ok(claimSlot(db,'title',10));
  assert.equal(claimSlot(db,'discovery',20),null);
  assert.ok(claimSlot(db,'discovery',150000));
  assert.equal(db.prepare('DELETE FROM slots WHERE token=?').run(old).changes,0);
  assert.equal(claimSlot(db,'title',150001),null);
});

test('parallel workers skip claimed titles and release on error', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'news-parallel-'));
  const path = join(dir,'test.sqlite');
  const store = openStore(path,new Set([qid]));
  const db = new DatabaseSync(path);
  t.after(() => {db.close(); store.close(); rmSync(dir,{recursive:true});});
  store.ingest(qid,[item]);
  let release;
  const first = translateNext(db,()=>new Promise(resolve=>{release=resolve;}));
  assert.equal(await translateNext(db,assert.fail),'idle');
  release({model:'unapproved', value:{}});
  await assert.rejects(first,/Unapproved/);
  assert.equal(await translateNext(db,()=>({model,value:{zh:'\u5927\u5b66',ja:'\u3042'}})),'saved');
});

test('parallel queue can lend eight slots to either producer', async () => {
  let active=0, peak=0;
  const submit=modelQueue(async () => {
    peak=Math.max(++active,peak);
    await new Promise(resolve=>setImmediate(resolve));
    active--;
  },async()=>{},()=>{},8);
  await Promise.all(Array.from({length:24},(_,i)=>submit(i<16?'discovery':'title')('test')));
  assert.equal(peak,8);
});
