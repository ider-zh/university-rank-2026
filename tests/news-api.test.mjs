import test from 'node:test';
import assert from 'node:assert/strict';
import { listen } from './api-listen.mjs';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { normalizeNews, openStore } from '../backend/api/news/store.mjs';
import { newsServer } from '../backend/api/news/server.mjs';
import { refresh } from '../backend/pipelines/news/refresh.mjs';

const id = 'Q13371';
const article = {
  title: '研究成果', url: 'https://example.org/story', publishedAt: '2026-10-03T09:00:00.000Z',
  source: 'Campus News', language: 'zh', sourceType: 'official',
};

test('the aggregate publisher normalizes the same public row as ingestion', () => {
  const row = normalizeNews({
    ...article, title: '  研究成果 ', url: article.url + '?utm_source=feed#top',
    publishedAt: '2026-10-03T17:00:00+08:00', private: true,
  });
  assert.deepEqual(row, article);
  assert.throws(() => normalizeNews({ ...article, url: 'http://example.org' }));
});

test('real HTTP serves only catalog schools and sees committed CLI imports across restarts', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'news-test-'));
  const path = join(dir, 'db.sqlite');
  const file = join(dir, 'articles.json');
  let store = openStore(path);
  const server = newsServer(store);
  t.after(() => {
    server.close();
    store.close();
    rmSync(dir, { recursive: true, force: true });
  });
  const api = await listen(server) + '/api/v1/schools/';
  const url = api + id + '/news';
  const empty = { schemaVersion: 1, entityId: id, updatedAt: null, items: [] };
  const origin = 'https://www.unirank.net';
  const initial = await fetch(url + '?refresh=true', { headers: { origin } });
  assert.equal(initial.status, 200);
  assert.equal(initial.headers.get('access-control-allow-origin'), origin);
  assert.equal(initial.headers.get('vary'), 'Origin');
  assert.match(initial.headers.get('cache-control'), /max-age=60/);
  assert.deepEqual(await initial.json(), empty);
  assert.equal((await fetch(url, { headers: { origin: origin + '.evil.example' } }))
    .headers.get('access-control-allow-origin'), null);
  for (const bad of ['Q1', 'Q013371', 'Q13371%2f', '13371', 'Q13371/other']) {
    assert.equal((await fetch(api + bad + '/news')).status, 404);
  }
  assert.equal((await fetch(url, { method: 'POST' })).status, 405);
  assert.equal((await fetch(url + '/import')).status, 404);
  writeFileSync(file, JSON.stringify([
    { ...article, url: article.url + '?utm_source=school#jump', extra: 'private' },
    article, { ...article, url: article.url + '2', publishedAt: '2026-10-04T10:00:00+08:00', sourceType: 'media' },
  ]));
  for (let n = 0; n < 2; n++) {
    await promisify(execFile)(process.execPath, ['backend/pipelines/news/refresh.mjs', 'import', id, file], {
      env: { ...process.env, NEWS_DB: path, NEWS_REVIEW: 'approved' },
    });
  }
  const payload = await (await fetch(url)).json();
  assert.equal(payload.updatedAt, new Date(payload.updatedAt).toISOString());
  assert.deepEqual(payload, { ...empty, updatedAt: payload.updatedAt, items: [
    { ...article, url: article.url + '2', publishedAt: '2026-10-04T02:00:00.000Z', sourceType: 'media' },
    article,
  ] });
  await new Promise(resolve => server.close(resolve));
  store.close();
  store = openStore(path);
  assert.deepEqual(JSON.parse(JSON.stringify(store.list(id))), payload);
});

test('refresh checks QIDs before collection, skips fresh schools, retains old data on failure', async t => {
  const store = openStore(':memory:', new Set([id, 'Q2']));
  t.after(() => store.close());
  let calls = 0;
  const fetchItems = async () => { calls++; return [article]; };
  await assert.rejects(refresh(store, [id, 'Q3'], { fetchItems }), /Unknown school/);
  assert.equal(calls, 0);
  const now = () => Date.parse('2026-12-01T00:00:00Z');
  await refresh(store, [id, id], { fetchItems, now });
  await refresh(store, [id], { fetchItems, now, ttl: 3600_000 });
  assert.equal(calls, 1);
  const before = store.list(id);
  for (const fail of [
    async () => { throw Error('network'); }, async () => [],
    async () => [{ ...article, title: 'should not leak' }, { ...article, url: 'javascript:alert(1)' }],
    async () => [{ ...article, publishedAt: '2026-10-03' }],
    async () => [{ ...article, publishedAt: '2026-02-31T00:00:00Z' }],
    async () => [{ ...article, url: 'http://example.org/story' }],
    async () => [{ ...article, language: 'en_US' }],
  ]) {
    assert.deepEqual(await refresh(store, [id], { fetchItems: fail }), [id]);
    assert.deepEqual(store.list(id), before);
  }
  await refresh(store, [id], { fetchItems, now: () => now() + 3600_000, ttl: 3600_000 });
  assert.equal(calls, 2);
  assert.equal(store.list('Q2').items.length, 0);
});

test('manual moderation survives later fetches and results are bounded', t => {
  const store = openStore(':memory:', new Set([id]));
  t.after(() => store.close());
  store.ingest(id, [article], { pending: true });
  assert.equal(store.list(id).items.length, 0);
  store.review(id, article.url, 'approved');
  assert.equal(store.list(id).items.length, 1);
  store.review(id, article.url, 'rejected');
  store.ingest(id, [article]);
  assert.equal(store.list(id).items.length, 0);
  store.ingest(id, Array.from({ length: 21 }, (_, index) => ({ ...article, url: article.url + index })));
  assert.equal(store.list(id).items.length, 8);
});
