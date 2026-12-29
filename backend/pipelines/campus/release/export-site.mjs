/** Export only owner-authorized, license-checked, hash-pinned campus photos. */
import { readFile, writeFile, mkdir, rename, readdir, lstat, unlink } from 'node:fs/promises';
import { existsSync, readFileSync } from 'node:fs';
import { resolve, join, dirname } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { receiptRoot, readReceipts } from './receipts.mjs';
import { readRelease, selectReleased } from './release.mjs';
import { materialize } from './interface.mjs';
import { buildRecords, buildManifest, validateManifest } from './manifest.mjs';
import { readReuseQids } from './reuse-albums.mjs';

const root = resolve(process.env.UNIRANK_DATA_ROOT ?? fileURLToPath(new URL('../../../../', import.meta.url)));
const sha256 = (data) => createHash('sha256').update(data).digest('hex');

export function readRegistry(rootDir = root) {
  return JSON.parse(readFileSync(join(rootDir, 'backend/pipelines/campus/collection/registry.json'), 'utf8'));
}

export function readCatalog(rootDir, file) {
  return JSON.parse(readFileSync(join(rootDir, 'backend/pipelines/campus/collection', file), 'utf8'));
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
  const missing = catalog.filter((entry) =>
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

/** QA reads local intake data. Production always starts from the explicit release. */
export async function exportSite({ rootDir = root, release, baseUrl, store, preview = false, limit } = {}) {
  const catalogRelease = release
    ?? JSON.parse(readFileSync(join(rootDir, 'src/data/catalog.json'), 'utf8')).release;
  const siteBase = baseUrl ?? `/media/${catalogRelease}/campus`;
  const directory = join(rootDir, preview ? 'archives/campus-v1' : 'archives/campus-release');
  const output = preview ? join(rootDir, 'archives/campus-preview')
    : join(rootDir, 'public/media', catalogRelease, 'campus');
  const target = store ?? fsStore(output);
  const index = preview ? null : await readRelease(directory);
  const ids = preview
    ? (await readdir(directory)).filter(name => name.endsWith('.json')).sort().map(name => name.slice(0, -5))
    : [...index.keys()];
  const summary = [];
  const expected = new Set();
  for (const qid of ids) {
    const file = join(directory, qid + '.json');
    const source = JSON.parse(await readFile(file, 'utf8'));
    if (qid !== source.qid) throw new Error(`E_REGISTRY_QID: ${qid}`);
    const { album, excluded, unresolved } = preview
      ? { album: source, excluded: [], unresolved: [] }
      : selectReleased(source, index, limit);
    for (const item of excluded) console.warn(`E_EXCLUDED: ${item.reason} ${item.key}`);
    for (const hash of unresolved) console.warn('E_UNRESOLVED: release pair absent from album ' + qid + ' ' + hash);
    if (!album.items.length) continue;
    const cache = preview ? cacheCandidates(rootDir, qid).find(dir => existsSync(dir)) : join(directory, qid);
    const receipts = preview ? await readReceipts(join(receiptRoot, qid), qid, process.env.CAMPUS_RUN_ID) : undefined;
    const manifest = await materialize(album, file, { release: catalogRelease, preview, cache, store: target, receipts, index });
    summary.push({ qid, manifest, photos: manifest.photos.length });
    expected.add(qid + '.json');
    for (const photo of manifest.photos) expected.add(join(qid, photo.hash + '.webp'));
  }
  for (const { qid, manifest } of summary) {
    await target.put(qid + '.json', Buffer.from(JSON.stringify(manifest)));
  }
  // DB-derived albums live in the campus schema; the exporter writes a sidecar
  // index listing their manifests and bytes. Treat those as expected so the
  // quarantine below never retires a record that came out of the database.
  const dbIndexPath = join(output, '.db-export.json');
  if (existsSync(dbIndexPath)) {
    const dbIndex = JSON.parse(await readFile(dbIndexPath, 'utf8'));
    expected.add('.db-export.json');
    for (const [qid, entry] of Object.entries(dbIndex.albums || {})) {
      expected.add(qid + '.json');
      for (const hash of entry.hashes || []) expected.add(join(qid, hash + '.webp'));
    }
  }
  // Astro copies all public files, including leftovers from earlier releases.
  // Quarantine stale files outside public when a photo or school is withdrawn.
  if (!store && !preview && existsSync(output)) {
    const retired = fsStore(join(rootDir, 'archives/campus-retired', catalogRelease));
    const reuseQids = readReuseQids(rootDir);
    for (const name of await readdir(output, { recursive: true })) {
      const top = String(name).split(/[\\/]/)[0];
      const qid = top.endsWith('.json') ? top.slice(0, -5) : top;
      if (reuseQids.has(qid)) continue;
      if (expected.has(name)) continue;
      const path = join(output, name);
      const stat = await lstat(path);
      if (stat.isDirectory()) continue;
      if (!stat.isFile()) throw new Error('E_UNEXPECTED_MEDIA: ' + name);
      const bytes = await readFile(path);
      await retired.put(sha256(bytes), bytes);
      await unlink(path);
    }
  }
  return { release: catalogRelease, baseUrl: siteBase, schools: summary };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const preview = process.argv.includes('--preview');
  const dryRun = process.argv.includes('--dry-run');
  const store = dryRun ? memoryStore() : undefined;
  const result = await exportSite({ preview, store });
  const report = {
    release: result.release,
    baseUrl: result.baseUrl,
    dryRun,
    schools: result.schools.map(school => ({
      qid: school.qid,
      photos: school.photos,
      rightsPending: school.manifest.photos.filter(p => p.rightsStatus === 'pending-rights').length,
    })),
  };
  if (dryRun) {
    await mkdir('reports', { recursive: true });
    await writeFile(join('reports', `campus-dry-run-${result.release}.json`),
      JSON.stringify(report, null, 2) + '\n');
  }
  for (const school of result.schools) {
    console.log(`${school.qid}: ${school.photos} photos (${preview ? 'local preview' : 'site'}${dryRun ? ', dry-run' : ''})`);
  }
}
