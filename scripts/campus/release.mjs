import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { licensed } from '../../src/lib/campus.mjs';

export function releaseIndex(manifest) {
  if (manifest?.version !== 1 || manifest.releaseBasis !== 'owner-authorized' ||
      manifest.releaseAuthorizedBy !== '负责人' ||
      !/^\d{4}-\d{2}-\d{2}$/.test(manifest.releaseAuthorizedAt) ||
      !Number.isFinite(Date.parse(manifest.releaseAuthorizedAt)) ||
      !Array.isArray(manifest.items)) throw new Error('E_RELEASE_BASIS');
  const index = new Map();
  for (const { qid, sha256 } of manifest.items) {
    if (!/^Q[1-9]\d*$/.test(qid) || !/^[a-f0-9]{64}$/.test(sha256)) throw new Error('E_RELEASE_KEY');
    if (!index.has(qid)) index.set(qid, new Set());
    if (index.get(qid).has(sha256)) throw new Error('E_RELEASE_DUPLICATE');
    index.get(qid).add(sha256);
  }
  return index;
}

export async function readRelease(directory = 'archives/campus-release') {
  return releaseIndex(JSON.parse(await readFile(join(directory, 'release-manifest.json'), 'utf8')));
}

const hasLicense = entry => licensed({ ...entry, source: entry.commonsPage });

// Preserve the supplied order and scores. Apply the limit only after checking
// the school/hash pair and every linked attribution, before reading any image.
export function selectReleased(album, index, limit = process.env.CAMPUS_MAX_PHOTOS ?? 60) {
  if (!Number.isSafeInteger(Number(limit)) || Number(limit) < 1) throw new Error('E_CAMPUS_LIMIT');
  const allowed = index.get(album.qid) ?? new Set();
  const missing = new Set(allowed);
  const excluded = [];
  const eligible = album.items.filter(item => {
    if (!allowed.has(item.sha256)) return false;
    missing.delete(item.sha256);
    const signed = item.reviewed === true &&
      typeof item.reviewer === 'string' && item.reviewer.trim().length > 0 &&
      typeof item.reviewedAt === 'string' && item.reviewedAt.trim().length > 0 &&
      item.affiliationVerified === true;
    if (!signed) { excluded.push(item.key); return false; }
    const credits = album.credits.filter(c => c.sha256 === item.sha256);
    if (['missing', 'suppressed'].includes(item.status)) return false;
    if (hasLicense(item) && credits.length && credits.every(hasLicense)) return true;
    excluded.push(item.key);
    return false;
  });
  if (missing.size) throw new Error('E_RELEASE_MISSING: ' + [...missing].join(', '));
  const items = eligible.slice(0, Number(limit));
  const keys = new Set(items.map(i => i.sha256));
  const credits = album.credits.filter(c => keys.has(c.sha256));
  return { album: { ...album, count: items.length, items, credits }, excluded };
}
