import test from 'node:test';
import assert from 'node:assert/strict';
import { copyFile, mkdir, readFile, mkdtemp, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import sharp from 'sharp';
import { convert, materialize, validateAlbum } from '../backend/pipelines/campus/release/interface.mjs';
import { readRelease, selectReleased, releaseIndex } from '../backend/pipelines/campus/release/release.mjs';
import { sha } from '../backend/pipelines/campus/release/album.mjs';
import { exportSite, memoryStore } from '../backend/pipelines/campus/release/export-site.mjs';
import { validManifest, altText } from '../contracts/campus.mjs';

const file = 'docs/examples/campus-album-v1/Q13371.json';
const sample = JSON.parse(await readFile(file));
const legacy = JSON.parse(await readFile(new URL('../backend/pipelines/campus/collection/harvard.json', import.meta.url)));
const index = await readRelease();

const signed = album => {
  for (const item of album.items) {
    item.reviewer = 'fixture-reviewer';
    item.reviewedAt = '2026-12-19T00:00:00Z';
    item.affiliationVerified = true;
  }
  return album;
};

test('v1 validates the reviewed Harvard sample against the unchanged legacy array', () => {
  assert.equal(validateAlbum(sample, file).count, 16);
  assert.deepEqual(sample.items.map(i => i.sha256), legacy.map(i => i.hash));
  assert.throws(() => validateAlbum(sample, file, true), /E_ADMISSION/);
  assert.throws(() => validateAlbum({ ...sample, count: 14 }, file), /E_COUNT/);
  assert.throws(() => validateAlbum({ ...sample, version: 'campus-album-v2' }, file), /E_SCHEMA/);
  assert.throws(() => validateAlbum(sample, 'harvard.json'), /E_FILENAME/);
  assert.throws(() => validateAlbum(sample, 'Q41506.json'), /E_TOP_QID/);
});

test('only an explicit school/hash pair can authorize a photo, independently of review', () => {
  validateAlbum(sample, file, true, index);
  const missing = new Map([['Q41506', index.get('Q13371')]]);
  assert.throws(() => validateAlbum(sample, file, true, missing), /E_ADMISSION/);
  assert.equal(selectReleased(sample, missing).album.count, 0);
  const clone = structuredClone(sample);
  clone.items[0].reviewed = false;
  clone.items[0].status = 'pending';
  assert.equal(validateAlbum(clone, file, true, index).items[0].reviewed, false);
});

test('release list keeps valid unique object keys; audit header fields are informational', async () => {
  const release = JSON.parse(await readFile('archives/campus-release/release-manifest.json'));
  // Owner/date header records the 2026-12-19 decision but no longer gates publish.
  assert.doesNotThrow(() => releaseIndex({
    ...release, releaseBasis: '', releaseAuthorizedBy: '', releaseAuthorizedAt: '',
  }));
  assert.throws(() => releaseIndex({ ...release, items: [{ qid: '../Q1', sha256: 'x' }] }), /E_RELEASE_KEY/);
  assert.throws(() => releaseIndex({ ...release, items: [...release.items, release.items[0]] }), /E_RELEASE_DUPLICATE/);
});

test('unreviewed items still enter a release when explicitly listed', () => {
  const album = signed(structuredClone(sample));
  album.items[0].reviewed = false;
  album.items[0].status = 'pending';
  const allowed = new Map([[album.qid, new Set(album.items.map(i => i.sha256))]]);
  const result = selectReleased(album, allowed);
  assert.equal(result.album.count, 16);
  assert.ok(result.album.items.some(i => i.sha256 === album.items[0].sha256));
  assert.equal(result.excluded.length, 0);
});

test('missing reviewer, timestamp and affiliation evidence does not block release', () => {
  const album = structuredClone(sample);
  album.items[0].reviewed = true;
  album.items[0].reviewer = null;
  album.items[0].reviewedAt = null;
  delete album.items[0].affiliationVerified;
  const allowed = new Map([[album.qid, new Set(album.items.map(i => i.sha256))]]);
  const result = selectReleased(album, allowed);
  assert.equal(result.album.count, 16);
  assert.equal(result.excluded.length, 0);
});

test('removing one authorization retires its bytes and leaves its sibling available', async () => {
  const rootDir = await mkdtemp(join(tmpdir(), 'campus-release-'));
  const source = 'archives/campus-release';
  const dir = join(rootDir, source);
  const qid = 'Q49108';
  await mkdir(join(dir, qid), { recursive: true });
  const release = JSON.parse(await readFile(join(source, 'release-manifest.json')));
  release.items = release.items.filter(item => item.qid === qid);
  const update = () => writeFile(join(dir, 'release-manifest.json'), JSON.stringify(release));
  await update();
  await copyFile(join(source, qid + '.json'), join(dir, qid + '.json'));
  const album = JSON.parse(await readFile(join(dir, qid + '.json')));
  for (const item of album.items) {
    item.reviewed = true;
    item.reviewer = 'fixture-reviewer';
    item.reviewedAt = '2026-12-19T00:00:00Z';
    item.affiliationVerified = true;
  }
  await writeFile(join(dir, qid + '.json'), JSON.stringify(album));
  for (const { sha256 } of release.items) {
    const key = join(qid, sha256 + '.webp');
    await copyFile(join(source, key), join(dir, key));
  }
  const opts = { rootDir, release: 'test' };
  assert.equal((await exportSite(opts)).schools[0].photos, 2);
  const removed = release.items.pop();
  await update();
  assert.equal((await exportSite(opts)).schools[0].photos, 1);
  const output = join(rootDir, 'public/media/test/campus');
  await assert.rejects(readFile(join(output, qid, removed.sha256 + '.webp')), { code: 'ENOENT' });
  const manifest = JSON.parse(await readFile(join(output, qid + '.json')));
  assert.deepEqual(manifest.photos.map(p => p.hash), [release.items[0].sha256]);
  release.items = [];
  await update();
  assert.deepEqual((await exportSite(opts)).schools, []);
  await assert.rejects(readFile(join(output, qid + '.json')), { code: 'ENOENT' });
});

test('limit follows the explicit release list, preserving input order beyond 16; unclear rights do not drop items', () => {
  const base = signed({ ...sample, items: [{ ...sample.items[0] }] }).items[0];
  const items = Array.from({ length: 64 }, (_, i) => ({ ...base, sha256: sha(String(i)) }));
  const credits = items.map(({ sha256 }) => ({ ...sample.credits[0], sha256 }));
  const album = { ...sample, items, credits, count: items.length };
  const allowed = new Map([[album.qid, new Set(items.slice(1).map(i => i.sha256))]]);
  // Unclear rights are recorded pending-rights, not excluded.
  items[1].author = ' ';
  credits[2].licenseUrl = '';
  items[3].license = '';
  const result = selectReleased(album, allowed);
  assert.equal(result.excluded.length, 1);
  assert.deepEqual(result.album.items, items.slice(1, 61));
  assert.equal(result.album.count, 60);
  assert.equal(result.album.credits.length, 60);
  assert.deepEqual(selectReleased(album, allowed, 17).album.items, items.slice(1, 18));
  assert.throws(() => selectReleased(album, allowed, 'invalid'), /E_CAMPUS_LIMIT/);
  const complete = new Map([[album.qid, new Set(items.map(i => i.sha256))]]);
  assert.equal(selectReleased(album, complete).album.count, 60);
  assert.equal(selectReleased(album, complete, 70).album.count, 64);
});

for (const [change, error] of [
  [{ qid: 'Q41506' }, /E_ITEM_QID/], [{ key: 'Q41506/' + sample.items[0].sha256 + '.webp' }, /E_KEY_QID/],
  [{ key: 'Q13371/' + '0'.repeat(64) + '.webp' }, /E_KEY_HASH/],
  [{ status: 'suppressed' }, /E_ADMISSION/], [{ author: '' }, /E_SCHEMA/],
  [{ score: { ...sample.items[0].score, total: 0 } }, /E_SCORE/],
]) {
  test(`reject invalid ${Object.keys(change)[0]} (${error.source})`, () => {
    const album = structuredClone(sample);
    validateAlbum(album, file, true, index);
    Object.assign(album.items[0], change);
    assert.throws(() => validateAlbum(album, file, true, index), error);
  });
}

test('single school, mixed QA, affiliation, small panorama, score, language fallback and invalid manifests', async () => {
  const cache = await mkdtemp(join(tmpdir(), 'album-test-'));
  const names = new Map([['Q13371', 'Harvard'], ['Q41506', 'Stanford'], ['Q49108', 'MIT']]);
  const bytes = await sharp({ create: { width: 1280, height: 320, channels: 3, background: '#846' } }).webp().toBuffer();
  const hash = sha(bytes);
  await writeFile(join(cache, hash + '.webp'), bytes);
  const row = { ...legacy[0], title: ' fIlE : ' + legacy[0].title, hash, rating: null };
  await assert.rejects(convert([row], { cache, names }), /E_ITEM_QID/);
  const [single] = await convert([row, row], { cache, names, qid: 'Q13371' });
  assert.equal(single.count, 1);
  assert.equal(single.items[0].title, legacy[0].title);
  assert.equal(single.credits[0].title, legacy[0].title);
  assert.equal(single.items[0].score, null);
  const [mit, stanford] = await convert([
    { ...row, qid: 'Q49108', reviewed: false, id: 4 },
    { ...row, qid: 'Q41506', reviewed: false, id: 0, rating: { theme: 1, technical: 1, composition: 1 } },
  ], { cache, names });
  assert.deepEqual(stanford.items[0].flags, { smallImage: true, lowScore: true });
  const store = memoryStore();
  const opts = { cache, release: 'test', store };
  await assert.rejects(materialize(mit, 'Q49108.json', opts), /E_ADMISSION/);
  assert.deepEqual(await store.keys(), []);
  const released = await materialize(mit, 'Q49108.json', { ...opts, index: new Map([[mit.qid, new Set([hash])]]) });
  assert.equal(released.photos.length, 1);
  assert.equal(released.photos[0].affiliationPending, undefined);
  assert.equal(released.preview, undefined);
  const qa = await materialize(mit, 'Q49108.json', { ...opts, preview: true });
  assert.equal(qa.photos[0].affiliationPending, true);
  assert.equal(validManifest(qa, 'Q49108', 'test'), false);
  const valid = m => validManifest(m, 'Q49108', 'test', true);
  assert(valid(qa));
  const photo = qa.photos[0];
  photo.caption[2] = null;
  assert.equal(altText(photo, 2), row.caption[1]);
  assert(valid(qa));
  // Bare photos:[] is rejected; only an explicit finished-run terminal marker
  // with a known reason and run metadata validates as the empty state.
  assert.equal(valid({ ...qa, photos: [] }), false);
  const empty = { ...qa, photos: [], galleryStatus: 'empty', emptyReason: 'no_candidate',
    runId: 'run-1', generatedAt: new Date().toISOString() };
  assert(valid(empty));
  // Empty credits are a pending-rights record and still validate; only bad
  // hashes/urls/scores/captions/schema shapes are rejected.
  const noCredits = { ...qa, photos: [{ ...photo, credits: [], rightsStatus: 'pending-rights' }] };
  assert(valid(noCredits));
  for (const invalid of [null, { ...qa, id: 'Q41506' }, { ...qa, photos: [photo, photo] },
    ...[null, { ...photo, url: '//example.invalid/a' }, { ...photo, total: 120 },
      { ...photo, caption: ['Q41506', 'good', null] }, { ...photo, caption: [null, null, null] }]
      .map(p => ({ ...qa, photos: [p] }))]) assert.equal(valid(invalid), false);
});
