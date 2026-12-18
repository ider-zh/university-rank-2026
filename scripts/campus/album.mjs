import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import sharp from 'sharp';

export const sha = (data) => createHash('sha256').update(data).digest('hex');

export const HASH_RE = /^[a-f0-9]{64}$/;

const PART_LIMITS = [35, 30, 20];
const DIVERSITY_WEIGHTS = [8, 4, 3];

/**
 * A reviewed Commons entry is eligible only when its author, license,
 * license URL and source page are internally consistent. Entries that fail
 * any check are rejected before any byte is read or scored.
 */
export function authorized(item) {
  const license = /^(CC BY|CC BY-SA) ([1-4]\.0|2\.5)$/.exec(item.license);
  const path = license
    ? 'licenses/' + (license[1] === 'CC BY' ? 'by' : 'by-sa') + '/' + license[2]
    : item.license === 'CC0'
      ? 'publicdomain/zero/1.0'
      : null;
  return (
    item.reviewed === true &&
    Boolean(item.author?.trim()) &&
    Boolean(path) &&
    /^https:\/\/commons\.wikimedia\.org\/wiki\/File:[^\s]+$/u.test(item.source) &&
    ['', '/', '/deed.en'].some((end) => item.licenseUrl === 'https://creativecommons.org/' + path + end)
  );
}

/**
 * Score the unique eligible record set. Diversity is computed after dedupe so
 * repeated identical captures do not depress the diversity weight.
 */
export function score(records) {
  const counts = [0, 1, 2].map((k) => {
    const map = new Map();
    for (const { features } of records) map.set(features[k], (map.get(features[k]) || 0) + 1);
    return map;
  });
  return records.map((item) => {
    const { theme, technical, composition } = item.rating || {};
    const frequency = counts.map((map, k) => map.get(item.features?.[k]));
    const diversity = Math.round(
      frequency.reduce((sum, n, k) => sum + DIVERSITY_WEIGHTS[k] / Math.sqrt(n || 1), 0),
    );
    const valid = [theme, technical, composition].every(
      (n, k) => Number.isInteger(n) && n >= 0 && n <= PART_LIMITS[k],
    );
    const parts = valid ? [theme, technical, composition, diversity] : null;
    const total = parts ? parts.reduce((a, b) => a + b) : null;
    return {
      ...item,
      frequency,
      diversity,
      parts,
      total,
      low: total !== null && total < 70,
      small: Math.max(item.width, item.height) < 1024 || Math.min(item.width, item.height) < 480,
    };
  });
}

/**
 * Load eligible, hash-verified WebP bytes and dedupe by hash before scoring.
 * `read(entry)` resolves to raw bytes or null; missing derivatives are skipped,
 * hash or format mismatches throw instead of being fabricated.
 */
export async function loadRecords(items, read) {
  const uniques = new Map();
  for (const item of items) {
    if (!authorized(item) || !HASH_RE.test(item.hash)) continue;
    const previous = uniques.get(item.hash);
    const credit = {
      author: item.author,
      title: item.title,
      license: item.license,
      licenseUrl: item.licenseUrl,
      source: item.source,
    };
    if (previous) {
      previous.credits.push(credit);
      continue;
    }
    const bytes = await read(item);
    if (!bytes) continue;
    if (sha(bytes) !== item.hash) throw new Error('Image hash mismatch');
    const image = sharp(bytes, { failOn: 'warning' });
    const { width, height, format } = await image.metadata();
    if (format !== 'webp') throw new Error('Expected WebP derivative');
    await image.stats();
    uniques.set(item.hash, { ...item, width, height, bytes, credits: [credit] });
  }
  return [...uniques.values()];
}

/** Standalone offline album: eligible records scored after dedupe, with embedded bytes. */
export async function collect(items, read) {
  const records = await loadRecords(items, read);
  return score(records).map((record) => ({
    ...record,
    image: 'data:image/webp;base64,' + record.bytes.toString('base64'),
  }));
}

export async function build(source, directory, output) {
  const catalog = JSON.parse(await readFile(source, 'utf8'));
  const photos = await collect(catalog, async (item) => {
    const candidate = resolve(directory, item.hash + '.webp');
    return existsSync(candidate) ? readFile(candidate) : null;
  });
  if (!photos.length) throw new Error('No cleared photos');
  const template = await readFile(new URL('./preview.html', import.meta.url), 'utf8');
  const logo = await readFile(new URL('../../public/unirank.svg', import.meta.url), 'base64');
  const data = photos.map(({ image, credits, caption, parts, total, low, small }) => ({
    image,
    credits,
    caption,
    parts,
    total,
    low,
    small,
  }));
  const page = template
    .replace('LOGO_DATA', logo)
    .replace('ALBUM_DATA', () => JSON.stringify(data).replaceAll('<', '\\u003c'));
  await mkdir(output, { recursive: true });
  await writeFile(resolve(output, 'Harvard.html'), page);
  await writeFile(
    resolve(directory, 'scores.json'),
    JSON.stringify(
      photos.map(({ image, ...item }) => item),
      null,
      2,
    ),
  );
  console.log(photos.length, 'images,', photos.filter((p) => p.parts).length, 'scored');
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  await build('scripts/campus/harvard.json', 'archives/harvard', resolve('archives/harvard/preview'));
}
