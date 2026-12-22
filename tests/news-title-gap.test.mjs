import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { openStore } from '../backend/news/store.mjs';
import { translateNext } from '../backend/news/translate.mjs';
import { model } from '../backend/news/opencode.mjs';

const qid = 'Q49112';
const other = 'Q49114';
const item = {
  title: 'Side Effects', language: 'en', publishedAt: '2026-12-11T20:49:49Z',
  source: 'Example', sourceType: 'official', url: 'https://example.org/side-effects',
};
const second = { ...item, title: 'Campus opens a clinic', url: 'https://example.org/clinic' };

function fresh(t, ids = [qid]) {
  const dir = mkdtempSync(join(tmpdir(), 'news-gap-'));
  const path = join(dir, 'news.sqlite');
  const store = openStore(path, new Set(ids));
  const db = new DatabaseSync(path);
  t.after(() => { db.close(); store.close(); rmSync(dir, { recursive: true }); });
  const due = target => db.prepare('SELECT next,gap,tries FROM news_target_retry WHERE qid=? AND original=? AND target=?')
    .get(qid, item.title, target);
  return { store, db, due };
}

// A headline written entirely in kanji is valid Japanese, but the ja guard needs kana.
// The article must stop being requested instead of burning the shared retry slot forever.
test('an unsatisfiable target records a gap after three tries and stops being requested', async t => {
  const { store, db, due } = fresh(t);
  store.ingest(qid, [item]);
  const jaOnly = () => ({ model, value: { ja: '副作用' } });
  assert.equal(await translateNext(db, () => ({ model, value: { zh: '副作用', ja: '副作用' } }), 1000), 'saved');
  assert.equal(due('ja').tries, 1);
  assert.equal(await translateNext(db, jaOnly, due('ja').next), 'deferred');
  assert.equal(due('ja').tries, 2);
  assert.equal(await translateNext(db, jaOnly, due('ja').next), 'deferred');
  assert.equal(due('ja').tries, 3);
  assert.equal(due('ja').gap, 1);
  // The saved Chinese title survives, and the closed target is never billed again.
  assert.equal(store.list(qid).items[0].translations.zh.title, '副作用');
  for (const now of [2 ** 40, 2 ** 44]) assert.equal(await translateNext(db, assert.fail, now), 'idle');
  assert.equal(db.prepare('SELECT count(*) AS n FROM news_target_retry WHERE gap=1').get().n, 1);
});

// The production article already carries a legacy ten-try row. It must be honoured and kept.
test('a legacy article-level retry row is respected, kept, and does not hide the gap', async t => {
  const { store, db, due } = fresh(t);
  store.ingest(qid, [item]);
  db.exec("CREATE TABLE IF NOT EXISTS news_retry (qid TEXT, original TEXT, language TEXT, tries INTEGER, " +
    'next INTEGER, PRIMARY KEY(qid,original,language))');
  db.prepare('INSERT INTO news_retry VALUES(?,?,?,10,?)').run(qid, item.title, 'en', 1797912750934);
  assert.equal(await translateNext(db, assert.fail, 1797912750000), 'idle');
  let calls = 0;
  const answer = () => { calls++; return { model, value: { ja: '副作用' } }; };
  assert.equal(await translateNext(db, answer, 1797912750934), 'deferred');
  assert.equal(await translateNext(db, answer, due('ja').next), 'deferred');
  assert.equal(await translateNext(db, answer, due('ja').next), 'deferred');
  assert.equal(calls, 3);
  assert.equal(due('ja').gap, 1);
  assert.equal(await translateNext(db, assert.fail, 2 ** 44), 'idle');
  const legacy = db.prepare('SELECT tries,next FROM news_retry WHERE qid=? AND original=?').get(qid, item.title);
  assert.equal(legacy.tries, 10);
  assert.equal(legacy.next, 1797912750934);
});

// A reply that does not line up with the batch says nothing about one language.
test('a misaligned reply keeps the article-level backoff and records no language gap', async t => {
  const { store, db } = fresh(t);
  store.ingest(qid, [item, second]);
  assert.equal(await translateNext(db, () => ({ model, value: { items: [{ zh: '副作用', ja: '副作用' }] } }), 1000), 'deferred');
  const retry = db.prepare('SELECT tries FROM news_retry WHERE qid=? AND original=?').get(qid, second.title);
  assert.equal(retry.tries, 1);
  assert.equal(db.prepare('SELECT count(*) AS n FROM news_target_retry').get().n, 0);
  assert.equal(await translateNext(db, assert.fail, 1001), 'idle');
});

test('a gapped target never blocks a different school or article', async t => {
  const { store, db, due } = fresh(t, [qid, other]);
  store.ingest(qid, [item]);
  const jaOnly = () => ({ model, value: { ja: '副作用' } });
  await translateNext(db, () => ({ model, value: { zh: '副作用', ja: '副作用' } }), 1000);
  for (let i = 0; i < 2; i++) await translateNext(db, jaOnly, due('ja').next);
  assert.equal(due('ja').gap, 1);
  store.ingest(other, [{ ...item, title: 'Library reopens', url: 'https://example.org/library' }],
    { now: new Date('2026-12-12T00:00:00Z') });
  let prompt = '';
  assert.equal(await translateNext(db, p => { prompt = p; return { model, value: { zh: '图书馆重新开放', ja: '図書館が再開' } }; }, 2 ** 40), 'saved');
  assert.ok(prompt.includes('Library reopens'));
  assert.ok(!prompt.includes('Side Effects'));
  assert.equal(store.list(other).items[0].translations.ja.title, '図書館が再開');
});