import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { assetFolders, inventory, verifyAssets } from './assets.mjs';

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), 'unirank-assets-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const catalog = 'catalog-20260913T072051Z';
  const sample = 'sample-20260913T072051Z';
  mkdirSync(join(root, 'src/data'), { recursive: true });
  for (const [name, release] of [['catalog', catalog], ['release', sample]]) {
    writeFileSync(join(root, 'src/data', name + '.json'), JSON.stringify({ release }));
  }
  for (const name of assetFolders) mkdirSync(join(root, 'public', name), { recursive: true });
  const sprite = join(root, 'public/media', sample, 'alumni/Q1.webp');
  mkdirSync(join(root, 'public/media', sample, 'alumni'), { recursive: true });
  writeFileSync(sprite, 'one');
  return { root, sprite, lock: { version: 1, catalog, sample, scope: 'isolated', inventory: inventory(root) } };
}

test('a missing or modified sprite invalidates the locked inventory', t => {
  const { root, sprite, lock } = fixture(t);
  const withdrawn = [createHash('sha256').update('one').digest('hex')];
  assert.throws(() => verifyAssets(root, { ...lock, withdrawn }, true), /Withdrawn/);
  writeFileSync(sprite, 'two');
  assert.throws(() => verifyAssets(root, lock, true), /digest mismatch/);
  rmSync(sprite);
  assert.throws(() => verifyAssets(root, lock, true), /digest mismatch/);
});

test('public builds require a lock, authorization and a withdrawal watermark', t => {
  const { root, lock } = fixture(t);
  assert.throws(() => verifyAssets(root, lock, false), /scope/);
  const publish = { ...lock, scope: 'public' };
  assert.throws(() => verifyAssets(root, publish, false), /rights/);
  assert.throws(() => verifyAssets(root, { ...publish, rights: 'approved' }, false), /review/);
  const approved = { ...publish, rights: 'approved', review: 'approved' };
  assert.throws(() => verifyAssets(root, approved, false), /watermark/);
  assert.throws(() => verifyAssets(root, { ...approved, withdrawalWatermark: 0 }, false), /withdrawal list/);
});
