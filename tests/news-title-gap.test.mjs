import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { openStore } from '../backend/api/news/store.mjs';
import { translateNext } from '../backend/pipelines/news/translate.mjs';
import { model } from '../backend/agents/news/model.mjs';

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
  return { store, db };
}

test('approved exact bilingual terms allow Japanese kanji without opening the script gate', async t => {
  const { store, db } = fresh(t);
  store.ingest(qid, [item]);
  assert.equal(await translateNext(db, () => ({ model, value: { zh: '副作用', ja: '副作用' } }), 1000), 'saved');
  assert.equal(store.list(qid).items[0].translations.ja.title,'副作用');
  assert.equal(await translateNext(db,assert.fail),'idle');
});

// The production article already carries a legacy ten-try row. It must be honoured and kept.
test('a legacy retry row is kept and quarantined without sending', async t => {
  const { store, db } = fresh(t);
  store.ingest(qid, [item]);
  db.exec("CREATE TABLE IF NOT EXISTS news_retry (qid TEXT, original TEXT, language TEXT, tries INTEGER, " +
    'next INTEGER, PRIMARY KEY(qid,original,language))');
  db.prepare('INSERT INTO news_retry VALUES(?,?,?,10,?)').run(qid, item.title, 'en', 1797912750934);
  assert.equal(await translateNext(db, assert.fail, 1797912750000), 'idle');
  assert.equal(await translateNext(db, assert.fail, 1797912750934), 'deferred');
  assert.equal(await translateNext(db, assert.fail, 2 ** 44), 'idle');
  assert.equal(db.prepare("SELECT count(*) n FROM translation_results WHERE reason='legacy'").get().n,2);
  const legacy = db.prepare('SELECT tries,next FROM news_retry WHERE qid=? AND original=?').get(qid, item.title);
  assert.equal(legacy.tries, 10);
  assert.equal(legacy.next, 1797912750934);
});

// A reply that does not line up with the batch says nothing about one language.
test('a misaligned reply freezes the batch without inventing a language gap', async t => {
  const { store, db } = fresh(t);
  store.ingest(qid, [item, second]);
  assert.equal(await translateNext(db, () => ({ model, value: { items: [{ zh: '副作用', ja: '副作用' }] } }), 1000), 'deferred');
  assert.equal(db.prepare("SELECT count(*) n FROM translation_results WHERE reason='alignment'").get().n,4);
  assert.equal(db.prepare('SELECT count(*) AS n FROM news_target_retry').get().n, 0);
  assert.equal(await translateNext(db, assert.fail, 1001), 'idle');
});

test('a gapped target never blocks a different school or article', async t => {
  const { store, db } = fresh(t, [qid, other]);
  store.ingest(qid, [item]);
  await translateNext(db, () => ({ model, value: { zh: '副作用', ja: '誤訳' } }), 1000);
  assert.equal(db.prepare("SELECT reason FROM translation_results WHERE target='ja'").get().reason, 'japanese-script');
  store.ingest(other, [{ ...item, title: 'Library reopens', url: 'https://example.org/library' }],
    { now: new Date('2026-12-12T00:00:00Z') });
  let prompt = '';
  assert.equal(await translateNext(db, p => { prompt = p; return { model, value: { zh: '图书馆重新开放', ja: '図書館が再開' } }; }, 2 ** 40), 'saved');
  assert.ok(prompt.includes('Library reopens'));
  assert.ok(!prompt.includes('Side Effects'));
  assert.equal(store.list(other).items[0].translations.ja.title, '図書館が再開');
});