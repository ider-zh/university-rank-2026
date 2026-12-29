import assert from 'node:assert/strict';
import { cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { assetFolders, inventory } from './frontend/scripts/assets.mjs';

const source = process.argv[2];
assert(source && !process.env.CF_PAGES, 'Usage: node stage-frontend.mjs <isolated fixture directory>');
const lock = { version: 1, scope: 'isolated' };
for (const [name, file] of [['catalog', 'catalog'], ['sample', 'release']]) {
  const pointer = 'src/data/' + file + '.json';
  lock[name] = JSON.parse(readFileSync(join(source, pointer))).release;
  assert.equal(lock[name], JSON.parse(readFileSync(join('frontend', pointer))).release, pointer);
}
lock.inventory = inventory(source);
for (const name of assetFolders) {
  const folder = join('public', name);
  const target = join('frontend', folder);
  if (!existsSync(target)) cpSync(join(source, folder), target, { recursive: true, errorOnExist: true, force: false });
}
assert.deepEqual(inventory('frontend'), lock.inventory, 'Existing frontend assets differ from fixture');
mkdirSync('frontend/.cache', { recursive: true });
writeFileSync('frontend/.cache/isolated.lock.json', JSON.stringify(lock) + '\n');
console.log('Staged', lock.inventory.files, 'isolated assets');
