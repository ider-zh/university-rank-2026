import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { rightsStatus } from '../../../../contracts/campus.mjs';

/**
 * Validate the explicit release list. The 2026-12-19 owner decision releases
 * every recoverable record on this list; review signatures and license
 * clearance are recorded, not gates. Structural integrity (schema version,
 * QID/hash shape, duplicates) still fails closed.
 */
export function releaseIndex(manifest) {
  if (manifest?.version !== 1 || !Array.isArray(manifest.items)) throw new Error('E_RELEASE_BASIS');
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

// Withdrawal states remain unpublished. A record that is merely unreviewed or
// whose license record is incomplete is still released and marked pending-rights.
const WITHDRAWN = new Set(['missing', 'suppressed']);

// Preserve the supplied order. Membership in the explicit release list is the
// admission check; review/license/affiliation evidence is not required to enter
// the artifact. Pairs listed in the release manifest but absent from the album
// are reported as unresolved instead of aborting the whole build.
export function selectReleased(album, index, limit = process.env.CAMPUS_MAX_PHOTOS ?? 60) {
  if (!Number.isSafeInteger(Number(limit)) || Number(limit) < 1) throw new Error('E_CAMPUS_LIMIT');
  const allowed = index.get(album.qid) ?? new Set();
  const missing = new Set(allowed);
  const excluded = [];
  const eligible = album.items.filter(item => {
    if (!allowed.has(item.sha256)) {
      excluded.push({ key: item.key, reason: 'unlisted' });
      return false;
    }
    missing.delete(item.sha256);
    if (WITHDRAWN.has(item.status)) {
      excluded.push({ key: item.key, reason: item.status });
      return false;
    }
    return true;
  });
  const items = eligible.slice(0, Number(limit));
  const keys = new Set(items.map(i => i.sha256));
  const credits = album.credits.filter(c => keys.has(c.sha256));
  return {
    album: { ...album, count: items.length, items, credits },
    excluded,
    unresolved: [...missing],
  };
}

/** Classify a credit's rights label without inventing a cleared license. */
export function classifyRights(entry) {
  return rightsStatus(entry);
}
