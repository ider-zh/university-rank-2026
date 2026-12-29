/** Campus gallery manifest: pure validation and record shaping.

Records are derived from reviewed, license-consistent entries and hash-verified
WebP bytes. Dedupe happens before scoring so a repeated capture cannot move the
diversity weights. The public manifest carries three-language captions,
attribution, measurements and scores; it never embeds model prompts or raw output.
 */
import { loadRecords, score } from './album.mjs';
import { licensed, validManifest } from '../../../../contracts/campus.mjs';
export { altText } from '../../../../contracts/campus.mjs';

/**
 * Shape records from eligible entries and restored WebP bytes.
 * `read(entry)` resolves to bytes or null; unavailable entries are skipped,
 * hash or format mismatches throw and are never fabricated.
 */
export async function buildRecords(catalog, read) {
  const records = await loadRecords(catalog, read);
  return score(records).map((record) => ({
    hash: record.hash,
    width: record.width,
    height: record.height,
    caption: record.caption,
    parts: record.parts,
    total: record.total,
    low: record.low,
    small: record.small,
    credits: record.credits,
    rightsStatus: record.rightsStatus ?? (record.credits?.every(licensed) ? 'licensed' : 'pending-rights'),
  }));
}

/** Attach stable public URLs to records and assemble the site manifest. */
export function buildManifest(qid, release, records, baseUrl) {
  const photos = records.map((record) => ({
    ...record,
    url: `${baseUrl}/${qid}/${record.hash}.webp`,
  }));
  return { schemaVersion: 1, release, id: qid, photos };
}

export function validateManifest(json, { release, qid, preview = false }) {
  if (!validManifest(json, qid, release, preview)) {
    throw new Error('Invalid campus manifest: check version, school, release, hash, URL, captions, score and license');
  }
  return true;
}
