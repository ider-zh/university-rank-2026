import assert from 'node:assert/strict';
import { copyFileSync, cpSync, lstatSync, mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { execFileSync } from 'node:child_process';
import { assetFolders, inventory, verifyAssets } from '../../../frontend/scripts/assets.mjs';

const json = path => JSON.parse(readFileSync(path, 'utf8'));

export function stage(source, output, approval, isolated, archive = false) {
  const { catalog, sample, withdrawalWatermark, withdrawn } = approval;
  const scope = isolated ? 'isolated' : 'public';
  assert.equal(approval.scope, scope);
  assert.equal(approval.version, 1);
  assert(Array.isArray(withdrawn), 'Missing withdrawals');
  assert(Number.isSafeInteger(withdrawalWatermark) && withdrawalWatermark >= 0, 'Missing withdrawal watermark');
  if (!isolated) {
    assert.equal(approval.rights, 'approved');
    assert.equal(approval.review, 'approved');
  }
  const content = inventory(source, new Set(withdrawn));
  assert.deepEqual(content, approval.inventory, 'Content is outside approved inventory');
  const lock = { version: 1, scope, catalog, sample, withdrawalWatermark, withdrawn, inventory: content };
  if (!isolated) {
    lock.rights = approval.rights;
    lock.review = approval.review;
  }
  for (const key of ['src', 'src/data']) {
    assert(lstatSync(join(source, key)).isDirectory(), 'Invalid pointer directory');
  }
  for (const name of ['catalog.json', 'release.json']) {
    const path = join(source, 'src/data', name);
    assert(lstatSync(path).isFile(), 'Invalid pointer');
    assert.deepEqual(Object.keys(json(path)), ['release']);
  }
  verifyAssets(source, lock, isolated);
  mkdirSync(output, { mode: 0o700 });
  for (const folder of assetFolders) {
    cpSync(join(source, 'public', folder), join(output, 'public', folder), { recursive: true });
  }
  mkdirSync(join(output, 'src/data'), { recursive: true });
  for (const name of ['catalog.json', 'release.json']) {
    const pointer = join(source, 'src/data', name);
    copyFileSync(pointer, join(output, 'src/data', name));
  }
  verifyAssets(output, lock, isolated);
  if (archive) {
    const python = process.env.UNIRANK_PYTHON ?? (process.platform === 'win32' ? 'python' : 'python3');
    const script = fileURLToPath(new URL('./archive_assets.py', import.meta.url));
    lock.archive = JSON.parse(execFileSync(python, ['-B', script, output], {
      input: JSON.stringify({ folders: assetFolders, inventory: content }),
      stdio: ['pipe', 'pipe', 'pipe'],
    }));
  }
  const file = join(output, isolated ? '.cache/isolated.lock.json' : 'assets.lock.json');
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file + '.partial', JSON.stringify(lock) + '\n', { flag: 'wx' });
  renameSync(file + '.partial', file);
  return content;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [source, output, approval, ...options] = process.argv.slice(2);
  assert(options.length === 0 || (options.length === 1 && options[0] === '--archive'));
  assert(source && output && approval, 'Expected source, new output directory and reviewed manifest');
  console.log(stage(resolve(source), resolve(output), json(approval), process.env.UNIRANK_ISOLATED_TEST === '1',
    options.includes('--archive')));
}
