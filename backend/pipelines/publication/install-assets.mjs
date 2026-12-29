import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream } from 'node:fs';
import { copyFile, lstat, mkdir, mkdtemp, readdir, rename, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { pipeline } from 'node:stream/promises';
import { createGunzip } from 'node:zlib';
import { extract } from 'tar-stream';
import { assetFolders, verifyAssets, verifyLock } from './assets.mjs';

const MiB = 1024 * 1024;

function bounded(max, hash) {
  return async function* (input) {
    let bytes = 0;
    for await (const chunk of input) {
      bytes += chunk.length;
      assert(bytes <= max, 'Asset package exceeds size limit');
      hash?.update(chunk);
      yield chunk;
    }
    if (hash) assert.equal(bytes, max, 'Asset package length mismatch');
  };
}

async function unpack(file, stage, inventory) {
  const archive = extract();
  const seen = new Set();
  let count = 0;
  async function write(header, body) {
    const directory = header.type === 'directory';
    assert(!header.linkname && !header.pax && (directory || header.type === 'file'), 'Invalid archive entry');
    const name = directory ? header.name.replace(/\/$/, '') : header.name;
    const parts = name.split('/');
    assert(parts[0] === 'public' && assetFolders.includes(parts[1]) && name.length <= 256 &&
      parts.every(part => /^[a-zA-Z0-9_-][a-zA-Z0-9._-]*$/.test(part) && !part.endsWith('.')), 'Invalid archive path');
    assert(!seen.has(name.toLowerCase()), 'Duplicate archive path');
    seen.add(name.toLowerCase());
    assert(seen.size <= 100000, 'Too many archive entries');
    const path = join(stage, name);
    if (directory) {
      assert.equal(header.size, 0);
      await mkdir(path, { recursive: true });
      body.resume();
      return;
    }
    assert(/\.(json|webp|png)$/.test(name) && ++count <= inventory.files, 'Unexpected archive file');
    assert(Number.isSafeInteger(header.size) && header.size >= 0 && header.size <= 128 * MiB, 'Invalid asset size');
    await mkdir(dirname(path), { recursive: true });
    await pipeline(body, createWriteStream(path, { flags: 'wx' }));
  }
  archive.on('entry', (header, body, next) => write(header, body).then(() => next(), next));
  await pipeline(createReadStream(file), createGunzip(), bounded(4096 * MiB), archive);
}

async function sourceStream(root, source, isolated) {
  if (isolated) {
    const path = join(root, 'assets.tar.gz');
    assert((await lstat(path)).isFile(), 'Expected an isolated archive');
    return createReadStream(path);
  }
  assert(URL.canParse(source), 'Invalid asset URL');
  const url = new URL(source);
  assert(url.protocol === 'https:' && !url.username && !url.password && !url.search && !url.hash, 'Expected fixed HTTPS asset URL');
  const result = await fetch(url, { redirect: 'error', signal: AbortSignal.timeout(300000) });
  assert.equal(result.status, 200, 'Asset download failed');
  assert(!result.headers.has('content-encoding'), 'Expected raw archive bytes');
  return result.body;
}

export async function installAssets(root, lock, source, isolated) {
  verifyLock(root, lock, isolated);
  const { bytes, sha256 } = lock.archive ?? {};
  assert(Number.isSafeInteger(bytes) && bytes > 0 && bytes <= 2048 * MiB &&
    /^[a-f0-9]{64}$/.test(sha256), 'Missing or invalid archive lock');
  const target = join(root, 'public');
  assert((await lstat(target)).isDirectory(), 'Expected a public directory');
  const existing = await readdir(target);
  assert(!existing.some(name => assetFolders.includes(name.toLowerCase())), 'Refusing to overwrite assets');
  const stage = await mkdtemp(join(root, '.assets-'));
  const installed = [];
  try {
    const file = join(stage, 'assets.tar.gz');
    const stream = await sourceStream(root, source, isolated);
    const hash = createHash('sha256');
    await pipeline(stream, bounded(bytes, hash), createWriteStream(file, { flags: 'wx' }));
    assert.equal(hash.digest('hex'), sha256, 'Archive digest mismatch');
    await unpack(file, stage, lock.inventory);
    await mkdir(join(stage, 'src/data'), { recursive: true });
    for (const name of ['catalog.json', 'release.json']) {
      await copyFile(join(root, 'src/data', name), join(stage, 'src/data', name));
    }
    verifyAssets(stage, lock, isolated);
    for (const folder of assetFolders) {
      await rename(join(stage, 'public', folder), join(target, folder));
      installed.push(folder);
    }
  } catch (error) {
    for (const folder of installed) await rename(join(target, folder), join(stage, 'public', folder));
    throw error;
  } finally {
    await rm(stage, { recursive: true, force: true });
  }
}
