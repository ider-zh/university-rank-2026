/** Campus gallery manifest: pure validation and record shaping.

Records are derived from reviewed, license-consistent entries and hash-verified
WebP bytes. Dedupe happens before scoring so a repeated capture cannot move the
diversity weights. The public manifest carries three-language captions,
attribution, measurements and scores; it never embeds model prompts or raw output.
 */
import { loadRecords, score, HASH_RE } from './album.mjs';

const PARTS_LIMITS = [35, 30, 20, 15];
const ALLOWED_LICENSE = /^(CC BY|CC BY-SA) ([1-4]\.0|2\.5)$|^CC0$|^Public domain$/;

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

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

/** Validate a manifest against the release and school id used to build it. */
export function validateManifest(json, { release, qid }) {
  assert(json && json.schemaVersion === 1, 'Invalid manifest schema');
  assert(json.release === release, 'Manifest release mismatch');
  assert(json.id === qid, 'Manifest school mismatch');
  assert(Array.isArray(json.photos), 'Photos must be an array');
  for (const photo of json.photos) {
    assert(HASH_RE.test(photo.hash), 'Invalid photo hash');
    assert(typeof photo.url === 'string' && photo.url.startsWith('/'), 'Invalid photo URL');
    assert(Number.isInteger(photo.width) && photo.width > 0, 'Invalid width');
    assert(Number.isInteger(photo.height) && photo.height > 0, 'Invalid height');
    assert(Array.isArray(photo.caption) && photo.caption.length === 3, 'Caption needs three languages');
    for (const line of photo.caption) {
      assert(typeof line === 'string' && line.trim().length > 4, 'Empty caption');
      assert(!/Q13371|AI |生成|来源|授权|翻译|wikimedia|source|機械翻訳/i.test(line), 'Caption carries internal labels');
    }
    if (photo.parts !== null) {
      assert(Array.isArray(photo.parts) && photo.parts.length === PARTS_LIMITS.length, 'Parts need four scores');
      photo.parts.forEach((value, index) => {
        assert(Number.isInteger(value) && 0 <= value && value <= PARTS_LIMITS[index], 'Part out of range');
      });
      assert(Number.isInteger(photo.total) && 0 <= photo.total <= 100, 'Total out of range');
    }
    assert(Array.isArray(photo.credits) && photo.credits.length > 0, 'Missing credits');
    for (const credit of photo.credits) {
      assert(typeof credit.author === 'string' && credit.author.trim(), 'Missing author');
      assert(ALLOWED_LICENSE.test(credit.license), 'Unapproved license');
      assert(/^https:\/\/commons\.wikimedia\.org\/wiki\/File:[^\s]+$/u.test(credit.source), 'Invalid source page');
      assert(credit.licenseUrl === 'https://creativecommons.org/publicdomain/zero/1.0/deed.en'
        || /^https:\/\/creativecommons\.org\/licenses\/(by|by-sa)\/[0-9.]+\/?$/.test(credit.licenseUrl),
        'Invalid license URL');
    }
  }
  return true;
}

/** Accessible alt text: description, plus score only when it exists. */
export function altText(photo, localeIndex) {
  const caption = photo.caption[localeIndex] ?? photo.caption[1];
  return photo.total === null ? caption : `${caption} · ${photo.total}/100`;
}
