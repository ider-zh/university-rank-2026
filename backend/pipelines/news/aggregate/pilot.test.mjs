import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { openStore } from '../../../api/news/store.mjs';
import { pilot, parseResults, beijingDay } from './pilot.mjs';
import { admitCandidate, initLive, decide, publish } from './publication.mjs';
import { retryAfterMs } from '../discovery/aggregate-fetch.mjs';

const qid = 'Q13371';
const story = {title:'Campus library opens', url:'https://news.harvard.edu/gazette/story/2026/12/new-library/',
  language:'en', publishedAt:'2026-12-16T01:00:00Z', source:'Harvard Gazette', sourceType:'official'};

async function fixture(t) {
  const dir = mkdtempSync(join(tmpdir(), 'aggregate-review-'));
  const live = join(dir,'news.sqlite'), path = join(dir,'review.sqlite');
  const store = openStore(live, new Set([qid]));
  const formal = new DatabaseSync(live);
  const db = new DatabaseSync(path);
  t.after(() => { db.close(); formal.close(); store.close(); rmSync(dir,{recursive:true}); });
  let at = Date.now(), calls = 0;
  const options = {path,live,now:()=>at,wait:async ms=>{at+=ms;},fetchText:async url=>{
    calls++;
    return url.endsWith('robots.txt') ? 'User-agent: *\nAllow: /' : '{"articles":[]}';
  }};
  initLive(formal,at-1000);
  await pilot(options);
  return {formal,db,store,options,calls:()=>calls};
}

test('pilot debits each request once and resumes interrupted work without publishing', async t => {
  const {db,store,options,calls} = await fixture(t);
  const sent = calls();
  assert.ok(sent > 0);
  assert.equal(db.prepare('SELECT count(*) n FROM requests').get().n,sent);
  db.exec("UPDATE jobs SET phase='request' WHERE qid='Q13371'");
  await pilot(options);
  assert.equal(calls(),sent);
  assert.equal(db.prepare('SELECT reason FROM jobs WHERE qid=?').get(qid).reason,'interrupted');
  assert.deepEqual(store.list(qid).items,[]);
  await assert.rejects(pilot({...options,path:options.live}),/Separate/);
  await assert.rejects(pilot({...options,scheduled:true,googleFixture:true}),/Offline/);
});

test('only reviewed candidates can leave the pending database', async t => {
  const {db,formal,store,options} = await fixture(t);
  const job = [beijingDay(options.now()),'gdelt',qid];
  db.prepare("INSERT INTO candidates VALUES(?,?,?,0,?,'raw',NULL,NULL)").run(...job,JSON.stringify(story));
  const key = admitCandidate(db,job,0,story,options.now());
  assert.equal(db.prepare('SELECT status FROM news').get().status,'pending');
  assert.throws(()=>publish(db,formal,key,options.now));
  assert.throws(()=>db.exec("UPDATE news SET status='approved'"),/aggregate review/);
  assert.deepEqual(store.list(qid).items,[]);
  decide(db,key,'rejected',options.now());
  assert.throws(()=>publish(db,formal,key,options.now));
  assert.deepEqual(store.list(qid).items,[]);
});

test('provider errors, retry dates and Beijing day boundaries stay distinct', () => {
  const at = Date.parse('2026-12-16T16:00:00Z');
  assert.equal(beijingDay(at-1),'2026-12-16');
  assert.equal(beijingDay(at),'2026-12-17');
  assert.equal(retryAfterMs('120'),120000);
  assert.equal(retryAfterMs('-3'),0);
  assert.equal(retryAfterMs(new Date(at+10000).toUTCString(),at),10000);
  assert.throws(()=>parseResults('gdelt','{}',{},at));
  assert.throws(()=>parseResults('google-rss','<html/>',{},at));
});
