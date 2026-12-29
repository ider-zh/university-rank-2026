import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { buffer } from 'node:stream/consumers';
import test from 'node:test';
import { gzipSync } from 'node:zlib';
import { pack } from 'tar-stream';
import { assetFolders, inventory, verifyAssets } from '../scripts/assets.mjs';
import { installAssets } from '../scripts/install-assets.mjs';

const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const catalog = 'catalog-20260101T000000Z';
const sample = 'sample-20260101T000000Z';
const path = 'public/media/' + catalog + '/campus/Q1.json';
const body = JSON.stringify({
  schemaVersion: 1, id: 'Q1', release: catalog, photos: [], galleryStatus: 'empty',
  emptyReason: 'no_candidate', runId: 'fixture', generatedAt: '2026-01-01T00:00:00Z',
});

test('Pages verifies a fixed archive before installing any public files', async t => {
  const root = mkdtempSync(join(tmpdir(), 'download-test-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(join(root, 'src/data'), { recursive: true });
  for (const [name, release] of [['catalog', catalog], ['release', sample]]) {
    writeFileSync(join(root, 'src/data', name + '.json'), JSON.stringify({ release }));
  }
  const source = join(root, 'sample');
  for (const name of assetFolders) mkdirSync(join(source, 'public', name), { recursive: true });
  mkdirSync(join(source, path, '..'), { recursive: true });
  writeFileSync(join(source, path), body);
  mkdirSync(join(root, 'public'));
  const lock = { scope: 'public', version: 1, catalog, sample, rights: 'approved', review: 'approved',
    withdrawalWatermark: 1, withdrawn: [], inventory: inventory(source) };
  const url = 'https://assets.invalid/release.tar.gz';
  let bytes;
  t.mock.method(globalThis, 'fetch', async (target, options) => {
    assert.equal(target.href, url);
    assert.equal(options.redirect, 'error');
    return new Response(bytes);
  });
  async function make(extra) {
    const tar = pack();
    for (const folder of assetFolders) tar.entry({ name: 'public/' + folder, type: 'directory' });
    if (extra) tar.entry(extra, Buffer.alloc(0));
    tar.entry({ name: path }, body);
    tar.finalize();
    bytes = gzipSync(await buffer(tar));
    lock.archive = { bytes: bytes.length, sha256: digest(bytes) };
  }
  for (const [extra, error] of [
    [{ name: 'public/data/../outside.json' }, /Invalid archive path/],
    [{ name: 'public/scripts/x.json' }, /Invalid archive path/],
    [{ name: 'public/data', type: 'directory' }, /Duplicate/],
    [{ name: 'public/data/ref', type: 'symlink', linkname: '../' }, /Invalid archive entry/],
    [{ name: 'public/data/ref', type: 'link', linkname: path }, /Invalid archive entry/],
  ]) {
    await make(extra);
    await assert.rejects(installAssets(root, lock, url, false), error);
  }
  await make();
  const install = override => installAssets(root, { ...lock, ...override }, url, false);
  await assert.rejects(installAssets(root, lock, 'http://assets.invalid/file', false), /HTTPS/);
  await assert.rejects(install({ archive: { ...lock.archive, bytes: 1 } }), /size limit/);
  await assert.rejects(install({ archive: { ...lock.archive, sha256: '0'.repeat(64) } }), /digest/);
  await assert.rejects(install({ withdrawn: [digest(body)] }), /Withdrawn/);
  await assert.rejects(install({ inventory: { files: 1, sha256: '0'.repeat(64) } }), /digest/);
  assert.deepEqual(readdirSync(join(root, 'public')), []);
  assert(!readdirSync(root).some(name => name.startsWith('.assets-')));
  await install();
  assert.deepEqual(verifyAssets(root, lock, false), lock.inventory);
  await assert.rejects(installAssets(root, lock, url, true), /Incorrect asset scope/);
  assert.throws(() => verifyAssets(root, { ...lock, withdrawn: [digest(body)] }, false), /Withdrawn/);
  await assert.rejects(install(), /overwrite/);
});
