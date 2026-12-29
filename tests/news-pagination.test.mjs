import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { listen } from './api-listen.mjs';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import test from 'node:test';
import { newsServer } from '../backend/api/news/server.mjs';
import { openStore } from '../backend/api/news/store.mjs';

const qid = 'Q49108';
const date = '2026-01-03T12:00:00.000Z';
const ids = new Set([qid, 'Q1']);
const hash = data => createHash('sha256').update(JSON.stringify(data)).digest('hex');

function fixture(t) {
  const dir = mkdtempSync(join(tmpdir(), 'news-older-'));
  const path = join(dir, 'test.sqlite');
  openStore(path, ids).close();
  const db = new DatabaseSync(path);
  const readers = [];
  t.after(() => {
    for (const store of readers) store.close();
    db.close();
    rmSync(dir, { recursive: true, force: true });
  });
  db.exec('PRAGMA synchronous=OFF');
  function add(n, { status = 'approved', id = qid, at = date, suffix = '', missing, agent = false } = {}) {
    const url = 'https://example.org/' + String(n).padStart(4, '0') + suffix;
    const title = 'Title ' + n, summary = 'Summary ' + n;
    const fields = [id, url, title, at, 'School', 'en', 'official'];
    db.prepare('INSERT INTO news VALUES (?,?,?,?,?,?,?,?)').run(...fields, status);
    if (missing !== 'summary') db.prepare('INSERT INTO news_details VALUES (?,?,?,?,NULL,NULL)').run(id,url,title,summary);
    for (const target of agent ? ['en','zh','ja'] : ['zh','ja']) {
      const model = target === 'en' ? 'original' : 'private-model';
      for (const [table, text] of [['news_titles', title], ['news_summaries', summary]]) {
        if (missing === table + target) continue;
        const value = target === 'en' || missing === 'fallback' ? text : target + ' ' + text;
        db.prepare('INSERT INTO ' + table + ' VALUES (?,?,?,?,?,?,?)').run(id,text,'en',target,value,model,date);
      }
    }
    return fields;
  }
  function reader() {
    const store = openStore(path, ids, { readOnly: true });
    readers.push(store);
    return store;
  }
  return { db, add, reader };
}

test('keyset pagination preserves same-time URL order, Unicode, older dates and additions', t => {
  const { add, reader } = fixture(t);
  const expected = [];
  for (let i = 1; i <= 61; i++) {
    const fields = add(i, { suffix: i === 8 ? '/大学/ニュース?項目=é&x=+' : '',
      at: i > 45 ? '2026-01-03T00:00:00.000Z' : date });
    expected.push(fields[1]);
  }
  const store = reader();
  const first = store.list(qid);
  assert.match(first.nextCursor, /^[A-Za-z0-9_-]+$/);
  add(0);
  add(99, { at: '2026-01-04T00:00:00.000Z' });
  const pages = [first];
  while (pages.at(-1).nextCursor) {
    assert.ok(pages.length < 9);
    pages.push(store.list(qid, pages.at(-1).nextCursor));
  }
  assert.deepEqual(pages.map(p => p.items.length), [8,8,8,8,8,8,8,5]);
  assert.deepEqual(pages.flatMap(p => p.items.map(x => x.url)), expected);
  assert.equal('nextCursor' in pages.at(-1), false);
  assert.throws(() => store.review(qid,expected[0],'rejected'), /readonly/);
});

test('filter before paging, with no empty button, stale disclosure or cross-school records', t => {
  const { db, add, reader } = fixture(t);
  for (let i = 0; i < 8; i++) add(i, { missing: 'summary' });
  add(20, { status: 'pending' });
  add(21, { status: 'rejected' });
  add(22, { missing: 'summary' });
  add(23, { missing: 'news_titleszh' });
  add(24, { missing: 'news_summariesja' });
  add(25, { missing: 'fallback' });
  add(26, { id: 'Q1' });
  const store = reader();
  const initial = store.list(qid);
  assert.equal(initial.items.length, 8);
  assert.equal('nextCursor' in initial, false);
  for (let i = 30; i < 38; i++) add(i);
  const { nextCursor } = store.list(qid);
  const next = store.list(qid, nextCursor);
  assert.equal(next.items.length, 8);
  assert.equal('nextCursor' in next, false);
  assert.equal(next.items[0].title, 'Title 30');
  assert.doesNotMatch(JSON.stringify(next), /private-model|translatedAt|news_key|draft|decision/);
  db.exec("UPDATE news SET status='rejected' WHERE title='Title 30'");
  assert.equal(store.list(qid,nextCursor).items.length, 7);
  db.exec("UPDATE news SET status='rejected' WHERE title='Title 7'");
  assert.equal(store.list(qid,nextCursor), null);
});

test('Agent articles require matching final decision, binding, fingerprint and publication', t => {
  const { db, add, reader } = fixture(t);
  db.exec(`
    CREATE TABLE aggregate_agent_gate(news_key TEXT PRIMARY KEY,binding TEXT);
    CREATE TABLE aggregate_agent_releases(news_key TEXT PRIMARY KEY,binding TEXT,draft TEXT,decision TEXT,released INTEGER);
    CREATE TABLE aggregate_publications(news_key TEXT PRIMARY KEY,fingerprint TEXT,released_at INTEGER);
  `);
  for (let i = 0; i < 8; i++) add(i);
  const fields = add(8, { agent: true, suffix: '/' });
  const key = hash([qid, fields[1].slice(0,-1)]);
  const store = reader();
  const hidden = () => assert.equal(store.list(qid).nextCursor, undefined);
  hidden();
  db.prepare('INSERT INTO aggregate_agent_gate VALUES (?,?)').run(key, 'bound');
  hidden();
  const decision = verdict => JSON.stringify({decision:{key,verdict,draft:'private'}});
  db.prepare('INSERT INTO aggregate_agent_releases VALUES (?,?,?,?,1)').run(key,'bound','private',decision('approved'));
  hidden();
  db.prepare('INSERT INTO aggregate_publications VALUES (?,?,1)').run(key,hash(fields));
  const cursor = store.list(qid).nextCursor;
  assert.ok(cursor);
  assert.equal(store.list(qid,cursor).items[0].title, 'Title 8');
  for (const sql of ["UPDATE aggregate_agent_gate SET binding='other'", "UPDATE aggregate_publications SET released_at=2",
    "UPDATE aggregate_publications SET fingerprint='other'", "UPDATE aggregate_agent_releases SET draft='other'",
    "UPDATE aggregate_agent_releases SET decision='{}'", "UPDATE aggregate_agent_releases SET decision=replace(decision,'approved','rejected')"]) {
    const restore = ['aggregate_agent_gate','aggregate_agent_releases','aggregate_publications']
      .map(table => [table, db.prepare('SELECT * FROM ' + table).get()]);
    db.exec(sql);
    hidden();
    assert.deepEqual(store.list(qid,cursor).items, []);
    for (const [table, row] of restore) {
      db.prepare('INSERT OR REPLACE INTO ' + table + ' VALUES (' + Object.keys(row).map(() => '?') + ')')
        .run(...Object.values(row));
    }
  }
});

test('GET/HEAD cursor errors fail closed, no-store pages coexist with the cached legacy response', async t => {
  const { add, reader } = fixture(t);
  for (let i = 0; i < 9; i++) {
    add(i);
    add(i, { id: 'Q1' });
  }
  const server = newsServer(reader());
  t.after(() => server.close());
  const base = await listen(server) + '/api/v1/schools/';
  const url = base + qid + '/news';
  const res = await fetch(url + '?refresh=true');
  assert.match(res.headers.get('cache-control'), /max-age=60/);
  const { nextCursor } = await res.json();
  const query = '?cursor=' + nextCursor;
  for (const bad of ['?cursor=', '?cursor=!', '?cursor=%FF', '?cursor=' + 'x'.repeat(8193), query + '=',
    query + '&cursor=', query + '&%63ursor=abc', '?cursor=' + Buffer.from(qid + '\n' + date + '\nx').toString('base64url')]) {
    const err = await fetch(url + bad);
    assert.equal(err.status, 400);
    assert.deepEqual(await err.json(), {error:'invalid_cursor'});
    assert.equal(err.headers.get('cache-control'), 'no-store');
  }
  assert.equal((await fetch(base+'Q1/news'+query)).status, 400);
  assert.equal((await fetch(base+'Q2/news'+query)).status, 404);
  assert.equal((await fetch(url+query,{method:'POST'})).status, 405);
  const head = await fetch(url+query,{method:'HEAD'});
  assert.equal(head.status, 200);
  assert.equal(head.headers.get('cache-control'),'no-store');
  assert.equal(await head.text(),'');
  const second = await fetch(url+query);
  assert.equal(second.headers.get('cache-control'),'no-store');
  const data = await second.json();
  assert.equal(data.items.length, 1);
  assert.equal(data.items[0].title, 'Title 8');
  assert.equal(data.nextCursor, undefined);
});
