import assert from 'node:assert/strict';
import { existsSync, lstatSync, readFileSync, readdirSync } from 'node:fs';
import { assetFolders, verifyAssets, verifyLock } from './assets.mjs';

const isolated = process.env.UNIRANK_ISOLATED_TEST === '1';
assert(!isolated || !process.env.CF_PAGES, 'Pages requires a public asset lock');
const lock = isolated ? '.cache/isolated.lock.json' : 'assets.lock.json';
assert(existsSync(lock), 'Missing asset lock: ' + lock);
assert(lstatSync(lock).isFile(), 'Expected a regular asset lock');
const shell = ['_headers', '_redirects', 'favicon.svg', 'unirank.svg', 'system/panel.js', 'system/panel.css', 'system/status.html'];
for (const file of readdirSync('public', { withFileTypes: true })) {
  if (assetFolders.includes(file.name)) continue;
  if (file.name === 'system' && file.isDirectory()) {
    for (const item of readdirSync('public/system', { withFileTypes: true })) {
      assert(item.isFile() && shell.includes('system/' + item.name), 'Unexpected status file: ' + item.name);
    }
  } else assert(file.isFile() && shell.includes(file.name), 'Unexpected public file: ' + file.name);
}
const approval = JSON.parse(readFileSync(lock, 'utf8'));
verifyLock('.', approval, isolated);
if (!assetFolders.some(name => existsSync('public/' + name))) {
  assert(isolated ? existsSync('assets.tar.gz') : process.env.UNIRANK_ASSET_URL, 'Missing asset source');
  const { installAssets } = await import('./install-assets.mjs');
  await installAssets('.', approval, process.env.UNIRANK_ASSET_URL, isolated);
}
const result = verifyAssets('.', approval, isolated);
console.log('Verified', result.files, 'files against', lock);
