/** Publish one-photo album entries that reuse an existing public hero image.
 *
 * Source of truth: backend/pipelines/campus/release/reuse-783.csv, derived from the 810-school
 * staging review. Only license-consistent rows are included. The hero WebP is
 * already tracked under public/media/<release>/heros; this module hard-links
 * (or copies) it into the campus gallery path at build time, so the image is
 * not duplicated in Git. No reviewer or license sign-off is fabricated.
 */
import { createHash } from 'node:crypto';
import { copyFile, link, mkdir, readFile, writeFile } from 'node:fs/promises';
import { existsSync, readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validManifest } from '../../../../contracts/campus.mjs';

const root = resolve(process.env.UNIRANK_DATA_ROOT ?? fileURLToPath(new URL('../../../../', import.meta.url)));
const sha256 = (data) => createHash('sha256').update(data).digest('hex');

function parseCsv(text) {
  const lines = text.replace(/^\uFEFF/, '').split(/\r?\n/).filter(Boolean);
  if (!lines.length) return [];
  const head = lines.shift().split(',');
  return lines.map((line) => {
    const out = [];
    let cur = '';
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const c = line[i];
      if (c === '"') {
        if (quoted && line[i + 1] === '"') { cur += '"'; i++; } else quoted = !quoted;
      } else if (c === ',' && !quoted) { out.push(cur); cur = ''; } else cur += c;
    }
    out.push(cur);
    return Object.fromEntries(head.map((h, i) => [h, out[i] ?? '']));
  });
}

export function readRelease(rootDir = root) {
  return JSON.parse(readFileSync(join(rootDir, 'src/data/catalog.json'), 'utf8')).release;
}

export async function readReuseRows(rootDir = root) {
  const file = join(rootDir, 'backend/pipelines/campus/release/reuse-783.csv');
  if (!existsSync(file)) return [];
  return parseCsv(await readFile(file, 'utf8'));
}

export function readReuseQids(rootDir = root) {
  // Synchronous helper for export-site cleanup; callers pass a small CSV.
  const file = join(rootDir, 'backend/pipelines/campus/release/reuse-783.csv');
  if (!existsSync(file)) return new Set();
  const text = readFileSync(file, 'utf8');
  return new Set(parseCsv(text).map((row) => row.qid));
}

function reuseCaption(row) {
  if (row.qid === 'Q4173330' && row.sha256 === 'b3467d6cac9e889007dd5533a07b2ef785914bd89952b59b426ff8bef1287d1f' &&
      row.title === 'Pont-à-Mousson ancienne université jésuite 1.jpg' && row.name_zh === '洛林大学' && row.name_en === 'University of Lorraine') {
    return [
      "蓬塔穆松旧耶稣会大学的庭院",
      "Courtyard of the former Jesuit university in Pont-à-Mousson",
      "ポンタ＝ムッソンの旧イエズス会大学の中庭",
    ];
  }
  if (row.qid === 'Q3551621' && row.sha256 === '465de50b7c4087e6a24e676d55615bf5f21860951a8f6d7af1d499ba8d7f3bbb' &&
      row.title === 'Sciences po.jpg' && row.name_zh === '里尔大学' && row.name_en === 'University of Lille') {
    return [
      "里尔政治学院正面的三座拱门",
      "Three arches on the facade of Sciences Po Lille",
      "リール政治学院の正面に並ぶ三つのアーチ",
    ];
  }
  return [`${row.name_zh}校园主图`, `${row.name_en} campus view`, 'キャンパス'];
}

export async function generateReuseAlbums({ rootDir = root, dryRun = false } = {}) {
  const release = readRelease(rootDir);
  const rows = await readReuseRows(rootDir);
  if (!rows.length) return { release, schools: 0, photos: 0, skipped: 0 };
  const heroDir = join(rootDir, 'public/media', release, 'heros');
  const output = join(rootDir, 'public/media', release, 'campus');
  const summary = { release, schools: 0, photos: 0, skipped: 0, pendingRights: 0, small: 0 };

  for (const row of rows) {
    const qid = row.qid;
    const hash = row.sha256;
    if (!/^Q[1-9]\d*$/.test(qid) || !/^[a-f0-9]{64}$/.test(hash)) throw new Error(`E_REUSE_KEY ${qid}`);
    const heroPath = join(heroDir, row.hero);
    if (!existsSync(heroPath)) throw new Error(`E_REUSE_HERO_MISSING ${qid} ${row.hero}`);
    const bytes = await readFile(heroPath);
    if (sha256(bytes) !== hash) throw new Error(`E_REUSE_HASH ${qid}`);
    const width = Number.parseInt(row.width, 10);
    const height = Number.parseInt(row.height, 10);
    if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0) throw new Error(`E_REUSE_DIM ${qid}`);
    const credit = {
      title: row.title,
      source: row.commonsPage,
      // Keep the spreadsheet escape in CSV, but display this verified account verbatim.
      author: qid === 'Q1517021' && hash === 'db924aa6cd05c05f4ed1a06e36f52612834cfaf53d87cb2d9df9bcc98670c36e' &&
        row.author === "'-wuppertaler" ? row.author.slice(1) : row.author,
      license: row.license,
      licenseUrl: String(row.licenseUrl).replace(/^http:\/\/creativecommons\.org\//, 'https://creativecommons.org/'),
    };
    const rights = row.rightsStatus === 'pending-rights' ? 'pending-rights' : 'licensed';
    const manifest = {
      schemaVersion: 1,
      release,
      id: qid,
      photos: [{
        hash,
        width,
        height,
        caption: reuseCaption(row),
        parts: null,
        total: null,
        low: false,
        small: Math.max(width, height) < 1024 || Math.min(width, height) < 480,
        credits: [credit],
        rightsStatus: rights,
        url: `/media/${release}/campus/${qid}/${hash}.webp`,
      }],
    };
    if (!validManifest(manifest, qid, release)) {
      throw new Error(`E_REUSE_MANIFEST ${qid} caption=${JSON.stringify(manifest.photos[0].caption)}`);
    }
    summary.schools += 1;
    summary.photos += 1;
    if (rights === 'pending-rights') summary.pendingRights += 1;
    if (manifest.photos[0].small) summary.small += 1;
    if (dryRun) continue;

    const targetDir = join(output, qid);
    await mkdir(targetDir, { recursive: true });
    await writeFile(join(output, `${qid}.json`), JSON.stringify(manifest));
    const target = join(targetDir, `${hash}.webp`);
    if (existsSync(target)) {
      const existing = await readFile(target);
      if (sha256(existing) === hash) { summary.skipped += 1; continue; }
    }
    try {
      await link(heroPath, target);
    } catch {
      await copyFile(heroPath, target);
    }
  }
  return summary;
}

if (process.argv[1] && fileURLToPath(import.meta.url) === resolve(process.argv[1])) {
  const dryRun = process.argv.includes('--dry-run');
  const result = await generateReuseAlbums({ dryRun });
  console.log(JSON.stringify(result, null, 2));
}
