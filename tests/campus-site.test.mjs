import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtemp, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import sharp from 'sharp';
import { buildRecords, validateManifest, altText, buildManifest } from '../backend/pipelines/campus/release/manifest.mjs';
import { exportSchool, memoryStore, fsStore } from '../backend/pipelines/campus/release/export-site.mjs';
import { authorized, HASH_RE } from '../backend/pipelines/campus/release/album.mjs';
import { licensed, readManifest } from '../contracts/campus.mjs';

const sha = (data) => createHash('sha256').update(data).digest('hex');

async function webpFixture(background = '#8a3523') {
  return sharp({ create: { width: 16, height: 12, channels: 3, background } })
    .webp().toBuffer();
}

function entryFromBytes(bytes, overrides = {}) {
  return {
    id: 1,
    author: 'Test Author',
    license: 'CC BY-SA 4.0',
    licenseUrl: 'https://creativecommons.org/licenses/by-sa/4.0',
    source: 'https://commons.wikimedia.org/wiki/File:Test.jpg',
    title: 'Test.jpg',
    hash: sha(bytes),
    inputHash: 'a'.repeat(64),
    originalHash: 'b'.repeat(64),
    features: ['hall', 'interior', 'warm'],
    caption: ['安嫩伯格大厅的木拱架', 'Timber arches in Annenberg Hall', 'アネンバーグホールの木造アーチ'],
    reviewed: true,
    rating: { image: true, theme: 29, technical: 27, composition: 18, evidence: ['a', 'b', 'c'] },
    ...overrides,
  };
}

test('eligible duplicates are merged before scoring; score stays stable', async () => {
  const bytes = await webpFixture();
  const entry = entryFromBytes(bytes);
  const duplicate = { ...entry, title: 'Alias.jpg', author: 'Second Author' };
  const records = await buildRecords([entry, duplicate], async () => bytes);
  assert.equal(records.length, 1);
  const [photo] = records;
  assert.equal(photo.credits.length, 2);
  assert.deepEqual(photo.caption, entry.caption);
  assert.deepEqual(photo.parts.slice(0, 3), [29, 27, 18]);
  assert.equal(photo.parts.length, 4);
  assert.equal(photo.total, photo.parts.reduce((a, b) => a + b, 0));
  assert.equal(photo.width, 16);
  assert.equal(photo.height, 12);

  const once = await buildRecords([entry], async () => bytes);
  assert.equal(once[0].total, photo.total);
});

test('unreviewed entries are still collected and read; review flag is not a gate', async () => {
  const bytes = await webpFixture('#111111');
  const entry = entryFromBytes(bytes, { reviewed: false });
  let read = 0;
  const records = await buildRecords([entry], async () => { read += 1; return bytes; });
  assert.equal(records.length, 1);
  assert.equal(read, 1);
  assert.equal(authorized(entry), true);
});

test('inconsistent license record is kept as pending-rights instead of blocking', async () => {
  const bytes = await webpFixture('#222222');
  const entry = entryFromBytes(bytes, {
    license: 'CC BY 2.0',
    licenseUrl: 'https://creativecommons.org/licenses/by-sa/2.0',
  });
  assert.equal(licensed(entry), false);
  const records = await buildRecords([entry], async () => bytes);
  assert.equal(records.length, 1);
  assert.equal(records[0].rightsStatus, 'pending-rights');
});

test('hash mismatch and non-WebP bytes throw; missing derivatives are skipped', async () => {
  const bytes = await webpFixture('#333333');
  const good = entryFromBytes(bytes);
  const badHash = entryFromBytes(bytes, { hash: 'c'.repeat(64) });
  await assert.rejects(() => buildRecords([badHash], async () => bytes), /hash mismatch/i);
  const jpeg = sharp({ create: { width: 16, height: 12, channels: 3, background: '#444' } }).jpeg().toBuffer();
  const badFormat = entryFromBytes(await jpeg);
  await assert.rejects(() => buildRecords([badFormat], async () => await jpeg), /WebP/i);
  const missing = entryFromBytes(await webpFixture('#555555'), { hash: sha(await webpFixture('#555555')) });
  const records = await buildRecords([missing], async () => null);
  assert.equal(records.length, 0);
  assert.ok(HASH_RE.test(good.hash));
});

test('manifest validation rejects bad hashes, captions, licenses and sources', () => {
  const manifest = {
    schemaVersion: 1, release: 'catalog-test', id: 'Q13371',
    photos: [{
      hash: 'not-a-hash', url: '/media/catalog-test/campus/Q13371/x.webp', width: 16, height: 12,
      caption: ['caption one', 'caption two', 'caption three'], parts: [29, 27, 18], total: 74,
      credits: [{ author: 'A', license: 'All rights reserved', licenseUrl: '', source: 'javascript:alert(1)' }],
    }],
  };
  assert.throws(() => validateManifest(manifest, { release: 'catalog-test', qid: 'Q13371' }), /hash|license|source|URL/i);
});

test('alt text omits the score segment when there is no rating', () => {
  const photo = { caption: ['中文描述', 'English description', '日本語の説明'], total: 82 };
  assert.equal(altText(photo, 0), '中文描述 · 82/100');
  assert.equal(altText({ ...photo, total: null }, 1), 'English description');
  assert.equal(altText({ ...photo, total: null }, 2), '日本語の説明');
});

test('memory store treats missing objects as null (404/403) and resume reuses bytes', async () => {
  const bytes = await webpFixture('#192c3c');
  const entry = entryFromBytes(bytes);
  const missing = entryFromBytes(await webpFixture('#ffffff'), {
    hash: 'c'.repeat(64), inputHash: 'd'.repeat(64), originalHash: 'e'.repeat(64),
    source: 'https://commons.wikimedia.org/wiki/File:Missing.jpg', title: 'Missing.jpg',
  });
  const store = memoryStore();
  assert.equal(await store.head(`Q13371/${entry.hash}.webp`), null);
  const readRestored = async (item) => (item.hash === entry.hash ? bytes : null);
  const result = await exportSchool({
    qid: 'Q13371', catalog: [entry, missing], release: 'catalog-test',
    baseUrl: '/media/catalog-test/campus', rootDir: process.cwd(), store,
    cacheDirs: [], readRestored,
  });
  assert.equal(result.photos, 1);
  assert.deepEqual(result.missing, ['c'.repeat(64)]);
  const stored = await store.head(`Q13371/${entry.hash}.webp`);
  assert.equal(stored.sha256, entry.hash);
  assert.equal(await store.get(`Q13371/${missing.hash}.webp`), null);
  validateManifest(result.manifest, { release: 'catalog-test', qid: 'Q13371' });
  assert.equal(result.manifest.photos[0].url, `/media/catalog-test/campus/Q13371/${entry.hash}.webp`);

  let writes = 0;
  const originalPut = store.put.bind(store);
  store.put = async (key, data) => { writes += 1; return originalPut(key, data); };
  await exportSchool({
    qid: 'Q13371', catalog: [entry], release: 'catalog-test',
    baseUrl: '/media/catalog-test/campus', rootDir: process.cwd(), store,
    cacheDirs: [], readRestored: async () => bytes,
  });
  assert.equal(writes, 0);
});

test('filesystem store writes bytes and reads them back with matching hash', async () => {
  const bytes = await webpFixture('#a3332b');
  const entry = entryFromBytes(bytes);
  const dir = await mkdtemp(join(tmpdir(), 'campus-store-'));
  const store = fsStore(dir);
  const result = await exportSchool({
    qid: 'Q13371', catalog: [entry], release: 'catalog-test',
    baseUrl: '/media/catalog-test/campus', rootDir: process.cwd(), store,
    cacheDirs: [], readRestored: async () => bytes,
  });
  assert.equal(result.photos, 1);
  const readback = await store.get(`Q13371/${entry.hash}.webp`);
  assert.equal(readback.sha256, entry.hash);
  assert.deepEqual(readback.bytes, bytes);
  const onDisk = await readFile(join(dir, `Q13371/${entry.hash}.webp`));
  assert.deepEqual(onDisk, bytes);
  assert.equal(await store.head('Q13371/does-not-exist.webp'), null);
});

test('forbidden object returns a 403 marker distinct from a 404 null', async () => {
  const store = memoryStore({ forbidden: ['Q13371/restricted.webp'] });
  assert.equal(await store.get('Q13371/absent.webp'), null);
  assert.equal(await store.head('Q13371/absent.webp'), null);
  const forbidden = await store.get('Q13371/restricted.webp');
  assert.equal(forbidden.status, 403);
  assert.equal(forbidden.forbidden, true);
  const forbiddenHead = await store.head('Q13371/restricted.webp');
  assert.equal(forbiddenHead.status, 403);
  assert.notDeepEqual(forbidden, null);
  assert.notEqual(forbidden, await store.get('Q13371/absent.webp'));
});

test('exportSchool aborts on a 403 and never puts the forbidden object', async () => {
  const bytes = await webpFixture('#2a3b4c');
  const entry = entryFromBytes(bytes);
  const store = memoryStore({ forbidden: [`Q13371/${entry.hash}.webp`] });
  await assert.rejects(
    () => exportSchool({
      qid: 'Q13371', catalog: [entry], release: 'catalog-test',
      baseUrl: '/media/catalog-test/campus', rootDir: process.cwd(), store,
      cacheDirs: [], readRestored: async () => bytes,
    }),
    /Forbidden/i,
  );
  assert.deepEqual(await store.keys(), []);
});

test('buildManifest keeps a per-school id and stable public URLs', async () => {
  const bytes = await webpFixture('#7a3b2e');
  const records = await buildRecords([entryFromBytes(bytes)], async () => bytes);
  const manifest = buildManifest('Q13371', 'catalog-test', records, '/media/catalog-test/campus');
  assert.equal(manifest.id, 'Q13371');
  assert.match(manifest.photos[0].url, /^\/media\/catalog-test\/campus\/Q13371\//);
});

const responseLike = (ok, contentType, body) => ({
  ok,
  headers: { get: (name) => (name === 'content-type' ? contentType : null) },
  json: async () => body,
});

test('readManifest treats a 200 text/html SPA fallback as no gallery', async () => {
  const htmlResponse = {
    ok: true,
    headers: { get: () => 'text/html; charset=utf-8' },
    json: async () => { throw new SyntaxError('Unexpected token <'); },
  };
  assert.equal(await readManifest(htmlResponse, 'Q49088', 'catalog-test', false), null);
});

test('readManifest treats a 404 and a malformed JSON body as no gallery', async () => {
  const notFound = responseLike(false, 'application/json', {});
  assert.equal(await readManifest(notFound, 'Q49088', 'catalog-test', false), null);
  const badJson = {
    ok: true,
    headers: { get: () => 'application/json; charset=utf-8' },
    json: async () => { throw new SyntaxError('Unexpected token'); },
  };
  assert.equal(await readManifest(badJson, 'Q49088', 'catalog-test', false), null);
  const wrongId = responseLike(true, 'application/json', { schemaVersion: 1, release: 'catalog-test', id: 'Q13371', photos: [] });
  assert.equal(await readManifest(wrongId, 'Q49088', 'catalog-test', false), null);
});

test('readManifest passes through a valid manifest unchanged', async () => {
  const bytes = await webpFixture('#8a2b2e');
  const records = await buildRecords([entryFromBytes(bytes)], async () => bytes);
  const manifest = buildManifest('Q13371', 'catalog-test', records, '/media/catalog-test/campus');
  const response = responseLike(true, 'application/json', manifest);
  assert.deepEqual(await readManifest(response, 'Q13371', 'catalog-test', false), manifest);
});
