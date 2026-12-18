import { createHash } from 'node:crypto';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import sharp from 'sharp';

export const sha = (data) => createHash('sha256').update(data).digest('hex');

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

export function score(items) {
  const counts = [0, 1, 2].map((k) => {
    const map = new Map();
    for (const { features } of items) map.set(features[k], (map.get(features[k]) || 0) + 1);
    return map;
  });
  return items.map((item) => {
    const { theme, technical, composition } = item.rating || {};
    const frequency = counts.map((map, k) => map.get(item.features[k]));
    const diversity = Math.round(frequency.reduce((sum, n, k) => sum + [8, 4, 3][k] / Math.sqrt(n), 0));
    const valid = [theme, technical, composition].every(
      (n, k) => Number.isInteger(n) && n >= 0 && n <= [35, 30, 20][k],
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

export async function collect(items, read) {
  const uniques = new Map();
  for (const item of items) {
    if (!authorized(item) || !/^[a-f0-9]{64}$/.test(item.hash)) continue;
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
    if (sha(bytes) !== item.hash) throw new Error('Image hash mismatch');
    const image = sharp(bytes, { failOn: 'warning' });
    const { width, height, format } = await image.metadata();
    if (format !== 'webp') throw new Error('Expected WebP derivative');
    await image.stats();
    uniques.set(item.hash, {
      ...item,
      width,
      height,
      credits: [credit],
      image: 'data:image/webp;base64,' + bytes.toString('base64'),
    });
  }
  return score([...uniques.values()]);
}

export async function build(source, directory, output) {
  const catalog = JSON.parse(await readFile(source, 'utf8'));
  const photos = await collect(catalog, (item) => readFile(resolve(directory, item.hash + '.webp')));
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
  await build('scripts/campus/harvard.json', 'archives/harvard', 'archives/harvard/preview');
}
