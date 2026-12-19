/** Export reviewed campus photographs into the static site bundle.

Run after `prepare.py` has restored the hash-pinned derivatives. Verified WebP
bytes are copied under the per-school media directory and a per-school manifest
is written atomically. Missing restored bytes are reported, never fabricated;
the site gallery simply has no photos for that school yet.

Storage is behind a small store interface so local filesystem and simulated
object-store rounds can be tested without a network. A missing object reads
back as null (404/403 semantics); bytes are read back from disk and hash-checked.
 */
import { readFile, writeFile, mkdir, rename, readdir } from 'node:fs/promises';
import { existsSync, readFileSync } from 'node:fs';
import { resolve, join, dirname } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { receiptRoot, readReceipts } from './receipts.mjs';
import { materialize } from './interface.mjs';
import { buildRecords, buildManifest, validateManifest } from './manifest.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const sha256 = (data) => createHash('sha256').update(data).digest('hex');

export function readRegistry(rootDir = root) {
  return JSON.parse(readFileSync(join(rootDir, 'scripts/campus/registry.json'), 'utf8'));
}

export function readCatalog(rootDir, file) {
  return JSON.parse(readFileSync(join(rootDir, 'scripts/campus', file), 'utf8'));
}

/** Filesystem store over a root directory. Keys are slash-separated relative paths. */
export function fsStore(rootDir) {
  const keyPath = (key) => join(rootDir, key);
  return {
    async get(key) {
      if (!existsSync(keyPath(key))) return null;
      const bytes = await readFile(keyPath(key));
      return { bytes, sha256: sha256(bytes) };
    },
    async head(key) {
      if (!existsSync(keyPath(key))) return null;
      const bytes = await readFile(keyPath(key));
      return { bytes, sha256: sha256(bytes), size: bytes.length };
    },
    async put(key, bytes) {
      await mkdir(dirname(keyPath(key)), { recursive: true });
      const target = keyPath(key);
      const tmp = target + '.tmp';
      await writeFile(tmp, bytes);
      await rename(tmp, target);
      return sha256(bytes);
    },
  };
}

/**
 * In-memory simulated object store for tests.
 * A missing object reads back as null (404). An object on the forbidden list
 * returns a 403 marker instead, so a permission rejection is never mistaken for
 * a 404 and never fabricated as a local copy.
 */
export function memoryStore({ forbidden = [] } = {}) {
  const objects = new Map();
  const blocked = new Set(forbidden);
  const forbiddenResult = { status: 403, forbidden: true };
  return {
    async get(key) {
      if (blocked.has(key)) return forbiddenResult;
      const bytes = objects.get(key);
      return bytes ? { bytes, sha256: sha256(bytes) } : null;
    },
    async head(key) {
      if (blocked.has(key)) return forbiddenResult;
      const bytes = objects.get(key);
      return bytes ? { bytes, sha256: sha256(bytes), size: bytes.length } : null;
    },
    async put(key, bytes) {
      objects.set(key, bytes);
      return sha256(bytes);
    },
    async keys() { return [...objects.keys()]; },
  };
}

function cacheCandidates(rootDir, qid) {
  const list = [join(rootDir, 'archives/campus', qid)];
  if (qid === 'Q13371') list.push(join(rootDir, 'archives/harvard'));
  return list;
}

function makeFileReader(rootDir, qid, cacheDirs) {
  const dirs = cacheDirs || cacheCandidates(rootDir, qid);
  return async (entry) => {
    for (const dir of dirs) {
      const candidate = join(dir, entry.hash + '.webp');
      if (existsSync(candidate)) return readFile(candidate);
    }
    return null;
  };
}

/** Build one school's records and push verified bytes to the store. */
export async function exportSchool({ qid, catalog, release, baseUrl, rootDir, store, cacheDirs, readRestored }) {
  const reader = readRestored ?? makeFileReader(rootDir, qid, cacheDirs);
  const records = await buildRecords(catalog, reader);
  const entryByHash = new Map(catalog.map((entry) => [entry.hash, entry]));
  const missing = catalog.filter((entry) => entry.reviewed === true &&
    !records.some((record) => record.hash === entry.hash));
  for (const record of records) {
    const key = `${qid}/${record.hash}.webp`;
    const existing = await store.head(key);
    if (existing?.status === 403) {
      // A permission rejection must abort the export instead of being treated as
      // a missing object and re-uploaded; never write over a 403 object.
      throw new Error(`Forbidden object on store: ${key}`);
    }
    if (existing?.sha256 !== record.hash) {
      const found = await reader(entryByHash.get(record.hash));
      if (found) await store.put(key, found);
    }
  }
  const manifest = buildManifest(qid, release, records, baseUrl);
  validateManifest(manifest, { release, qid });
  return { qid, manifest, missing: missing.map((entry) => entry.hash), photos: records.length };
}

/** Export every school in the registry. Returns a summary suitable for reports. */
export async function exportSite({ rootDir = root, release, baseUrl, store, preview = false } = {}) {
  const registry = readRegistry(rootDir);
  const catalogRelease = release
    ?? JSON.parse(readFileSync(join(rootDir, 'src/data/catalog.json'), 'utf8')).release;
  const siteBase = baseUrl ?? `/media/${catalogRelease}/campus`;
  const target = store ?? fsStore(preview ? join(rootDir, 'archives/campus-preview')
    : join(rootDir, 'public/media', catalogRelease, 'campus'));
  const summary = [];
  const versionDir = join(rootDir, 'archives/campus-v1');
  const files = preview
    ? (await readdir(versionDir)).filter(name => name.endsWith('.json')).sort()
    : Object.keys(registry).map(id => id + '.json');
  for (const name of files) {
    const qid = name.slice(0, -5);
    const file = !preview && registry[qid]?.album ? join(rootDir, registry[qid].album) : join(versionDir, name);
    const album = JSON.parse(await readFile(file, 'utf8'));
    if (qid !== album.qid) throw new Error(`E_REGISTRY_QID: ${qid}`);
    const cache = cacheCandidates(rootDir, qid).find(dir => existsSync(dir)) ?? join(rootDir, 'archives/campus', qid);
    const receipts = await readReceipts(join(receiptRoot, qid), qid, process.env.CAMPUS_RUN_ID);
    const manifest = await materialize(album, file, { release: catalogRelease, preview, cache, store: target, receipts });
    summary.push({ qid, manifest, photos: manifest.photos.length });
  }
  for (const { qid, manifest } of summary) {
    await target.put(qid + '.json', Buffer.from(JSON.stringify(manifest)));
  }
  return { release: catalogRelease, baseUrl: siteBase, schools: summary };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const preview = process.argv.includes('--preview');
  const result = await exportSite({ preview });
  for (const school of result.schools) {
    console.log(`${school.qid}: ${school.photos} photos (${preview ? 'local preview' : 'site'})`);
  }
}
