import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { constants } from 'node:fs';
import { lstat, open } from 'node:fs/promises';
import { join } from 'node:path';
import { createCatalog } from './site-catalog.mjs';

export const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const maxSize = 64 * 1024 * 1024;
const decoder = new TextDecoder('utf-8', { fatal: true });
const decode = bytes => JSON.parse(decoder.decode(bytes));

// Only publisher-owned immutable directories are mounted here. Check every
// component, including the pointer, before trusting any manifest member.
export async function read(root, name, limit, expected) {
  const parts = name.split('/');
  const leaf = parts.pop();
  let dir = root;
  for (const part of parts) {
    dir = join(dir, part);
    assert((await lstat(dir)).isDirectory());
  }
  const path = join(dir, leaf);
  assert((await lstat(path)).isFile());
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW);
  try {
    const stat = await file.stat();
    assert(stat.isFile() && stat.nlink === 1 && stat.size <= limit);
    const bytes = await file.readFile();
    assert(bytes.length === stat.size);
    if (expected) assert(bytes.length === limit && digest(bytes) === expected);
    return bytes;
  } finally {
    await file.close();
  }
}

async function load(root, version, isolated, policy) {
  const dir = 'releases/' + version + '/';
  const raw = await read(root, dir + 'manifest.json', maxSize);
  assert(digest(raw) === version);
  const manifest = decode(raw);
  const { schema, scope, catalog, sample, files, withdrawalWatermark, withdrawn,
    restricted = isolated ? [] : undefined } = manifest;
  assert(schema === 1 && scope === (isolated ? 'isolated' : 'public'));
  if (!isolated) assert(manifest.rights === 'approved' && manifest.review === 'approved');
  assert(typeof catalog === 'string' && /^catalog-\d{8}T\d{6}Z$/.test(catalog));
  assert(typeof sample === 'string' && /^sample-\d{8}T\d{6}Z$/.test(sample));
  assert(Number.isSafeInteger(withdrawalWatermark) && withdrawalWatermark >= 0 && withdrawalWatermark >= policy.watermark);
  assert(Array.isArray(withdrawn) && withdrawn.every(hash));
  assert(Array.isArray(restricted) && restricted.every(hash));
  const pending = new Set(restricted);
  const permanent = new Set(withdrawn);
  if (policy.watermark === withdrawalWatermark) assert.deepEqual(pending, policy.restricted);
  for (const id of policy.withdrawn) assert(permanent.has(id));
  // A later rights decision can clear a restriction but never a withdrawal.
  policy.watermark = withdrawalWatermark;
  policy.restricted = pending;
  policy.withdrawn = permanent;
  const denied = id => policy.withdrawn.has(id) || policy.restricted.has(id);

  const members = new Map();
  assert(Array.isArray(files) && files.length);
  for (const item of files) {
    const { name, sha256, size } = item;
    assert(typeof name === 'string' && /^(?:public|src\/data)\/(?:[\w-]+\/)*[\w-][\w.-]*\.(?:json|png|webp)$/.test(name));
    assert(!members.has(name) && hash(sha256) && !denied(sha256));
    assert(Number.isSafeInteger(size) && size > 0 && size <= maxSize);
    members.set(name, item);
  }
  async function bytes(name) {
    const member = members.get(name);
    assert(member && !denied(member.sha256));
    return read(root, dir + name, member.size, member.sha256);
  }
  const json = async name => decode(await bytes(name));
  assert.equal((await json('src/data/catalog.json')).release, catalog);
  assert.equal((await json('src/data/release.json')).release, sample);
  const data = await createCatalog({ version, release: catalog, sample, members, bytes, json, isolated, denied });
  return { data, generation: permanent.size, withdrawalWatermark };
}

export function siteSnapshots(root, isolated) {
  const policy = { watermark: -1, withdrawn: new Set(), restricted: new Set() };
  let cached;
  async function current() {
    const { version } = decode(await read(root, 'current.json', 256));
    assert(hash(version));
    return version;
  }
  return async function query(version, route) {
    const active = await current();
    const stat = await lstat(join(root, 'releases', active, 'manifest.json'), { bigint: true });
    assert(stat.isFile() && stat.nlink === 1n);
    const stamp = [active, stat.ino, stat.size, stat.ctimeNs, stat.mtimeNs].join(':');
    if (cached?.stamp !== stamp) {
      const pending = load(root, active, isolated, policy);
      cached = { stamp, pending };
      pending.catch(() => { if (cached?.pending === pending) cached = undefined; });
    }
    const entry = cached;
    const { data: catalog, generation, withdrawalWatermark } = await entry.pending;
    const result = !version ? catalog.site : version === active ? await catalog.get(route) : undefined;
    // Never answer from the previous release after an asynchronous read.
    if (await current() !== active || entry !== cached || (version && version !== active)) return { status: 409 };
    assert(generation === policy.withdrawn.size && withdrawalWatermark === policy.watermark);
    return result == null ? { status: 404 } : { status: 200, result };
  };
}
