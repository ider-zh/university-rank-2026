import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { lstatSync, readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { licensed, validManifest } from '../../../contracts/campus.mjs';

export const assetFolders = ['content', 'data', 'media', 'news', 'overviews', 'school-profiles', 'us-data'];
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const json = file => JSON.parse(readFileSync(file, 'utf8'));

export function inventory(root, withdrawn = new Set(), filesByPath) {
  const hash = createHash('sha256');
  const base = join(root, 'public');
  assert(!lstatSync(base).isSymbolicLink(), 'Linked public directory');
  let files = 0;
  function visit(path) {
    const target = join(base, path);
    const stat = lstatSync(target);
    assert(!stat.isSymbolicLink(), 'Linked asset: ' + path);
    if (stat.isDirectory()) {
      for (const name of readdirSync(target).sort()) {
        assert(/^[a-zA-Z0-9_-][a-zA-Z0-9._-]*$/.test(name), 'Invalid asset name: ' + name);
        visit(path + '/' + name);
      }
      return;
    }
    assert(stat.isFile() && stat.nlink === 1 && /\.(json|webp|png)$/.test(path), 'Unexpected asset: ' + path);
    const digest = sha256(readFileSync(target));
    assert(!withdrawn.has(digest), 'Withdrawn asset: ' + path);
    filesByPath?.set(path, digest);
    hash.update(path + '\0' + digest + '\n');
    files++;
  }
  for (const folder of assetFolders) {
    assert(lstatSync(join(base, folder)).isDirectory(), 'Invalid asset folder: ' + folder);
    visit(folder);
  }
  return { files, sha256: hash.digest('hex') };
}

export function verifyLock(root, lock, isolated) {
  assert.equal(lock.version, 1, 'Unsupported asset lock');
  assert.equal(lock.scope, isolated ? 'isolated' : 'public', 'Incorrect asset scope');
  if (!isolated) {
    assert.equal(lock.rights, 'approved', 'Missing publication rights');
    assert.equal(lock.review, 'approved', 'Missing publication review');
    assert(Number.isSafeInteger(lock.withdrawalWatermark) && lock.withdrawalWatermark >= 0, 'Missing withdrawal watermark');
    assert(Array.isArray(lock.withdrawn), 'Missing withdrawal list');
  }
  const catalog = json(join(root, 'src/data/catalog.json')).release;
  const sample = json(join(root, 'src/data/release.json')).release;
  assert.match(catalog, /^catalog-\d{8}T\d{6}Z$/);
  assert.match(sample, /^sample-\d{8}T\d{6}Z$/);
  assert.equal(lock.catalog, catalog);
  assert.equal(lock.sample, sample);
  const withdrawn = lock.withdrawn ?? [];
  assert(Array.isArray(withdrawn) && withdrawn.every(hash => /^[a-f0-9]{64}$/.test(hash)), 'Invalid withdrawals');
  assert(Number.isSafeInteger(lock.inventory?.files) && lock.inventory.files > 0 &&
    /^[a-f0-9]{64}$/.test(lock.inventory.sha256), 'Invalid asset inventory');
}

export function verifyAssets(root, lock, isolated, filesByPath) {
  verifyLock(root, lock, isolated);
  assert.deepEqual(inventory(root, new Set(lock.withdrawn), filesByPath), lock.inventory, 'Asset inventory or digest mismatch');
  const catalog = lock.catalog;
  const albums = join(root, 'public/media', catalog, 'campus');
  const manifests = readdirSync(albums).filter(name => name.endsWith('.json'));
  assert(manifests.length, 'Missing campus albums');
  for (const name of manifests) {
    const id = name.slice(0, -5);
    const album = json(join(albums, name));
    assert(validManifest(album, id, catalog), 'Invalid album: ' + name);
    for (const photo of album.photos) {
      if (!isolated) assert(photo.rightsStatus === 'licensed' && photo.credits.length && photo.credits.every(licensed), 'Unlicensed campus photo: ' + id);
      assert.equal(sha256(readFileSync(join(albums, id, photo.hash + '.webp'))), photo.hash);
    }
  }
  return lock.inventory;
}
