import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, unlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { stage } from '../backend/pipelines/publication/stage-assets.mjs';
import { assetFolders, inventory, verifyAssets } from '../backend/pipelines/publication/assets.mjs';

test('stage only the frozen inventory and keep isolated releases distinct', t => {
  const root = mkdtempSync(join(tmpdir(), 'asset-test-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const source = join(root, 'source');
  const output = join(root, 'package');
  const catalog = 'catalog-20260101T000000Z';
  const sample = 'sample-20260101T000000Z';
  const write = (path, obj) => {
    const file = join(source, path);
    mkdirSync(join(file, '..'), { recursive: true });
    writeFileSync(file, JSON.stringify(obj));
    return file;
  };
  for (const name of assetFolders) mkdirSync(join(source, 'public', name), { recursive: true });
  write('src/data/catalog.json', { release: catalog });
  write('src/data/release.json', { release: sample });
  for (const release of [catalog, sample]) {
    write('public/data/' + release + '/manifest.json', { release });
    write('public/media/' + release + '/manifest.json', { release });
  }
  const file = write('public/media/' + catalog + '/campus/Q1.json', {
    schemaVersion: 1, id: 'Q1', release: catalog, photos: [], galleryStatus: 'empty',
    emptyReason: 'no_candidate', runId: 'fixture', generatedAt: '2026-01-01T00:00:00Z',
  });
  const approval = { version: 1, scope: 'isolated', catalog, sample, withdrawalWatermark: 1,
    withdrawn: [], inventory: inventory(source) };
  for (const name of ['review', 'rights', 'withdrawalWatermark', 'withdrawn']) {
    const incomplete = { ...approval, scope: 'public', review: 'approved', rights: 'approved' };
    delete incomplete[name];
    assert.throws(() => stage(source, output, incomplete, false), { code: 'ERR_ASSERTION' });
    assert(!existsSync(output));
  }
  const withdrawn = [createHash('sha256').update(readFileSync(file)).digest('hex')];
  assert.throws(() => stage(source, output, { ...approval, withdrawn }, true), /Withdrawn asset/);
  assert.equal(stage(source, output, approval, true).files, 5);
  assert(!existsSync(join(output, 'assets.lock.json')));
  const lock = JSON.parse(readFileSync(join(output, '.cache/isolated.lock.json')));
  assert.deepEqual(verifyAssets(output, lock, true), approval.inventory);
  assert.throws(() => verifyAssets(output, lock, false), /scope/);
  writeFileSync(join(output, 'public/data', sample, 'manifest.json'), '{}');
  assert.throws(() => verifyAssets(output, lock, true), /digest mismatch/);

  function pack(name, manifest = approval) {
    const dir = join(root, name);
    stage(source, dir, manifest, true, true);
    const archive = readFileSync(join(dir, 'assets.tar.gz'));
    const { archive: metadata } = JSON.parse(readFileSync(join(dir, '.cache/isolated.lock.json')));
    assert.deepEqual(metadata, { bytes: archive.length, sha256: createHash('sha256').update(archive).digest('hex') });
    return metadata.sha256;
  }
  const hash = pack('first');
  assert.equal(pack('second'), hash);
  write('public/news/changes.json', {});
  assert.throws(() => pack('unapproved'), /outside approved/);
  assert.notEqual(pack('changed', { ...approval, inventory: inventory(source) }), hash);
  const link = join(source, 'public/content/link');
  symlinkSync(join(source, 'src'), link, 'junction');
  assert.throws(() => pack('linked'), /Linked asset/);
  unlinkSync(link);
  write('public/data/' + 'a'.repeat(101) + '.json', {});
  assert.throws(() => pack('long', { ...approval, inventory: inventory(source) }), /name is too long/);
  assert(!existsSync(join(root, 'long/.cache/isolated.lock.json')));
  assert(!existsSync(join(root, 'long/assets.tar.gz')));
});
