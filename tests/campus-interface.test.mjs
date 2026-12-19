import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, mkdtemp, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import sharp from 'sharp';
import { convert, materialize, validateAlbum } from '../scripts/campus/interface.mjs';
import { sha } from '../scripts/campus/album.mjs';
import { memoryStore } from '../scripts/campus/export-site.mjs';
import { validManifest, altText } from '../src/lib/campus.mjs';

const file = 'docs/examples/campus-album-v1/Q13371.json';
const sample = JSON.parse(await readFile(file));
const legacy = JSON.parse(await readFile('scripts/campus/harvard.json'));
const hashes = new Set(sample.items.map(i => i.sha256));
const receipts = { runId: 'fixture', qid: sample.qid, intake: hashes, cdn: hashes, reuse: new Set() };
const approved = () => {
  const album = structuredClone(sample);
  for (const item of album.items) Object.assign(item, { affiliationVerified: true, storageVerified: true, cdnVerified: true,
    missing: ['reviewer', 'reviewedAt'] });
  return album;
};

test('v1 validates the reviewed Harvard sample against the unchanged legacy array', () => {
  assert.equal(validateAlbum(sample, file).count, 16);
  assert.deepEqual(sample.items.map(i => i.sha256), legacy.map(i => i.hash));
  assert.throws(() => validateAlbum(sample, file, true), /E_ADMISSION.*affiliationVerified.*storageVerified/);
  assert.throws(() => validateAlbum({ ...sample, count: 14 }, file), /E_COUNT/);
  assert.throws(() => validateAlbum({ ...sample, version: 'campus-album-v2' }, file), /E_SCHEMA/);
  assert.throws(() => validateAlbum(sample, 'harvard.json'), /E_FILENAME/);
  assert.throws(() => validateAlbum(sample, 'Q41506.json'), /E_TOP_QID/);
});

test('approval flags cannot substitute for matching receipts', () => {
  assert.throws(() => validateAlbum(approved(), file, true), /intakeReceipt,cdnReceipt/);
  assert.throws(() => validateAlbum(approved(), file, true, { ...receipts, cdn: new Set() }), /cdnReceipt/);
});

for (const [change, error] of [
  [{ qid: 'Q41506' }, /E_ITEM_QID/], [{ key: 'Q41506/' + sample.items[0].sha256 + '.webp' }, /E_KEY_QID/],
  [{ key: 'Q13371/' + '0'.repeat(64) + '.webp' }, /E_KEY_HASH/],
  [{ reviewed: false }, /E_ADMISSION.*reviewed/], [{ affiliationVerified: false }, /E_ADMISSION.*affiliation/],
  [{ cdnVerified: false }, /E_ADMISSION.*cdnVerified/], [{ storageVerified: false }, /E_ADMISSION.*storageVerified/],
  [{ status: 'suppressed' }, /E_ADMISSION/], [{ author: '' }, /E_SCHEMA/],
  [{ score: { ...sample.items[0].score, total: 0 } }, /E_SCORE/],
]) {
  test(`reject invalid ${Object.keys(change)[0]} (${error.source})`, () => {
    const album = approved();
    validateAlbum(album, file, true, receipts);
    Object.assign(album.items[0], change);
    assert.throws(() => validateAlbum(album, file, true, receipts), error);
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
  await assert.rejects(materialize(mit, 'Q49108.json', opts), /E_ADMISSION.*reviewed/);
  assert.deepEqual(await store.keys(), []);
  const qa = await materialize(mit, 'Q49108.json', { ...opts, preview: true });
  assert.equal(qa.photos[0].affiliationPending, true);
  assert.equal(validManifest(qa, 'Q49108', 'test'), false);
  const valid = m => validManifest(m, 'Q49108', 'test', true);
  assert(valid(qa));
  const photo = qa.photos[0];
  photo.caption[2] = null;
  assert.equal(altText(photo, 2), row.caption[1]);
  assert(valid(qa));
  assert(valid({ ...qa, photos: [] }));
  for (const invalid of [null, { ...qa, id: 'Q41506' }, { ...qa, photos: [photo, photo] },
    ...[null, { ...photo, url: '//example.invalid/a' }, { ...photo, total: 120 }, { ...photo, credits: [] },
      { ...photo, caption: ['Q41506', 'good', null] }, { ...photo, caption: [null, null, null] }]
      .map(p => ({ ...qa, photos: [p] }))]) assert.equal(valid(invalid), false);
});
