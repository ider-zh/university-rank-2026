/** Export reviewed campus photographs into the static site bundle.

Run after `prepare.py` has restored the hash-pinned derivatives. Verified WebP
bytes are copied under the per-school media directory and a per-school manifest
is written atomically. Missing restored bytes are reported, never fabricated;
the site gallery simply has no photos for that school yet.

Storage is behind a small store interface so local filesystem and simulated
object-store rounds can be tested without a network. A missing object reads
back as null (404/403 semantics); bytes are read back from disk and hash-checked.
 */
import { readFile, writeFile, mkdir, rename } from 'node:fs/promises';
import { existsSync, readFileSync } from 'node:fs';
import { resolve, join, dirname } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';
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
export async function exportSite({ rootDir = root, release, baseUrl, store, cacheDirs } = {}) {
  const registry = readRegistry(rootDir);
  const catalogRelease = release
    ?? JSON.parse(readFileSync(join(rootDir, 'src/data/catalog.json'), 'utf8')).release;
  const siteBase = baseUrl ?? `/media/${catalogRelease}/campus`;
  const target = store ?? fsStore(join(rootDir, 'public/media', catalogRelease, 'campus'));
  const summary = [];
  for (const [qid, spec] of Object.entries(registry)) {
    const catalog = readCatalog(rootDir, spec.catalog);
    summary.push(await exportSchool({
      qid, catalog, release: catalogRelease, baseUrl: siteBase,
      rootDir, store: target, cacheDirs,
    }));
  }
  return { release: catalogRelease, baseUrl: siteBase, schools: summary };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = await exportSite({});
  for (const school of result.schools) {
    console.log(`${school.qid}: ${school.photos} photos, ${school.missing.length} missing`);
  }
  const manifestDir = join(root, 'public/media', result.release, 'campus');
  await mkdir(manifestDir, { recursive: true });
  for (const school of result.schools) {
    const manifestPath = join(manifestDir, `${school.qid}.json`);
    const tmp = manifestPath + '.tmp';
    await writeFile(tmp, JSON.stringify(school.manifest));
    await rename(tmp, manifestPath);
  }
  console.log(`campus bundle under ${manifestDir}`);
}
