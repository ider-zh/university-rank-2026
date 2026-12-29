import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import sharp from 'sharp';
import { authorized, collect, score, sha } from '../backend/pipelines/campus/release/album.mjs';

const catalog = JSON.parse(await readFile(new URL('../backend/pipelines/campus/collection/harvard.json', import.meta.url)));
const sample = catalog[0];

test('Harvard catalog has reviewed three-language captions, attribution and validated measurements', () => {
  assert.equal(catalog.length, 16);
  assert.equal(new Set(catalog.map((p) => p.hash)).size, 16);
  for (const entry of catalog) {
    assert.ok(authorized(entry));
    assert.equal(entry.caption.length, 3);
    for (const line of entry.caption) {
      assert.ok(line.length > 4);
      assert.doesNotMatch(line, /Q13371|AI |生成|来源|授权|翻译|wikimedia|source|機械翻訳/i);
    }
    assert.equal(entry.features.length, 3);
    if (entry.rating) {
      assert.equal(entry.rating.image, true);
      assert.notEqual(score([entry])[0].parts, null);
    }
  }
});

test('tiny and low-rated photos survive, content repeats share decoding and keep credits', async () => {
  const bytes = await sharp({ create: { width: 12, height: 9, channels: 3, background: 'red' } })
    .webp()
    .toBuffer();
  const item = { ...sample, hash: sha(bytes), rating: { theme: 1, technical: 2, composition: 3 } };
  let reads = 0;
  const entries = await collect([item, { ...item, title: 'alias' }], async () => {
    reads++;
    return bytes;
  });
  assert.equal(reads, 1);
  assert.equal(entries.length, 1);
  const [photo] = entries;
  assert.equal(photo.credits.length, 2);
  assert.deepEqual([photo.width, photo.height, photo.small, photo.low, photo.total], [12, 9, true, true, 21]);
});

test('unreviewed or pending-rights entries are still collected; unsafe sources and bad bytes fail closed', async () => {
  const bytes = await sharp({ create: { width: 12, height: 9, channels: 3, background: 'red' } })
    .webp()
    .toBuffer();
  const make = overrides => ({ ...sample, ...overrides, hash: sha(bytes) });
  // Review signatures do not gate publication. The rights label follows the
  // license record: a valid CC credit stays licensed; a non-standard or empty
  // author/license record is carried as pending-rights.
  const unreviewed = await collect([make({ reviewed: false })], async () => bytes);
  assert.equal(unreviewed.length, 1);
  assert.equal(unreviewed[0].credits[0].rightsStatus, 'licensed');
  for (const invalid of [{ license: 'All rights reserved' }, { author: '' }]) {
    const entries = await collect([make(invalid)], async () => bytes);
    assert.equal(entries.length, 1);
    assert.equal(entries[0].credits[0].rightsStatus, 'pending-rights');
  }
  // A non-http(s) source scheme remains fail-closed.
  await assert.rejects(
    collect([make({ source: 'javascript:alert(1)' })], async () => bytes),
    /E_SOURCE_SCHEME/,
  );
  await assert.rejects(
    collect([sample], async () => Buffer.from('wrong')),
    /hash mismatch/,
  );
  const bad = Buffer.from('not an image');
  await assert.rejects(collect([{ ...sample, hash: sha(bad) }], async () => bad));
});

test('missing or out of range measurements stay pending and diversity uses the whole set', () => {
  const [one] = score([sample]);
  const [first, second, third] = score([
    sample,
    { ...sample, rating: null },
    { ...sample, rating: { ...sample.rating, technical: 31 } },
  ]);
  assert.equal(one.diversity, 15);
  assert.ok(first.diversity < one.diversity);
  assert.deepEqual(first.frequency, [3, 3, 3]);
  assert.equal(second.total, null);
  assert.equal(third.total, null);
  assert.equal(second.low, false);
});
