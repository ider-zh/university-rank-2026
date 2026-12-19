import { readFileSync } from 'node:fs';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { basename, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { parseArgs } from 'node:util';
import Ajv from 'ajv';
import sharp from 'sharp';
import { sha, score, HASH_RE } from './album.mjs';
import { receiptRoot, readReceipts, verification, withReceipts } from './receipts.mjs';
import { licensed, validScore, cleanTitle } from '../../src/lib/campus.mjs';
import { buildManifest, validateManifest } from './manifest.mjs';

const schema = JSON.parse(readFileSync(new URL('../../schemas/campus-album-v1.json', import.meta.url)));
const check = new Ajv({ allErrors: true }).compile(schema);
const readJson = async file => JSON.parse(await readFile(file, 'utf8'));
const partsOf = s => s ? [s.topic, s.technical, s.composition, s.diversity] : null;
const creditOf = ({ sha256, title, commonsPage, author, license, licenseUrl }) =>
  ({ sha256, title: cleanTitle(title), commonsPage, author, license, licenseUrl });
const siteCredit = ({ title, commonsPage, author, license, licenseUrl }) =>
  ({ title: cleanTitle(title), source: commonsPage, author, license, licenseUrl });

function requireField(ok, code, detail) {
  if (!ok) throw new Error(`${code}: ${detail}`);
}

export function blockers(item, receipts) {
  const reasons = [];
  if (!licensed(siteCredit(item))) reasons.push('license');
  if (item.affiliationVerified !== true) reasons.push('affiliationVerified');
  if (item.reviewed !== true || item.status !== 'reviewed') reasons.push('reviewed');
  if (item.storageVerified !== true) reasons.push('storageVerified');
  if (item.cdnVerified !== true) reasons.push('cdnVerified');
  const proof = verification(item, receipts);
  if (!proof.storageVerified) reasons.push('intakeReceipt');
  if (!proof.cdnVerified) reasons.push('cdnReceipt');
  return reasons;
}

export function validateAlbum(album, file, publish = false, receipts) {
  requireField(/^Q[1-9]\d*\.json$/.test(basename(file)), 'E_FILENAME', file);
  requireField(basename(file) === `${album?.qid}.json`, 'E_TOP_QID', file);
  requireField(check(album), 'E_SCHEMA', JSON.stringify(check.errors));
  for (const entry of [...album.items, ...album.credits]) {
    entry.title = cleanTitle(entry.title);
    requireField(entry.title, 'E_TITLE', entry.sha256);
  }
  requireField(Number.isFinite(Date.parse(album.generatedAt)), 'E_DATE', 'generatedAt');
  requireField(album.count === album.items.length, 'E_COUNT', file);
  const hashes = new Set();
  const rejected = [];
  for (const [n, item] of album.items.entries()) {
    const at = `items[${n}]`;
    requireField(item.qid === album.qid, 'E_ITEM_QID', at);
    requireField(item.key.split('/')[0] === item.qid, 'E_KEY_QID', at);
    requireField(item.key === `${item.qid}/${item.sha256}.webp`, 'E_KEY_HASH', at);
    requireField(!hashes.has(item.sha256), 'E_DUPLICATE', at);
    hashes.add(item.sha256);
    requireField(item.reviewedAt === null || Number.isFinite(Date.parse(item.reviewedAt)), 'E_DATE', at);
    requireField(validScore(partsOf(item.score), item.score?.total ?? null), 'E_SCORE', at);
    if (item.flags) {
      requireField(item.flags.lowScore === (item.score != null && item.score.total < 70) &&
        item.width && item.height && item.flags.smallImage ===
        (Math.min(item.width, item.height) < 480 || Math.max(item.width, item.height) < 1024), 'E_FLAGS', at);
    }
    const reasons = blockers(item, receipts);
    if (publish && reasons.length) rejected.push(`${at} ${reasons.join(',')}`);
    requireField(album.credits.some(c => Object.entries(creditOf(item)).every(([k,v]) => c[k] === v)),
      'E_CREDITS', at);
  }
  for (const c of album.credits) {
    requireField(hashes.has(c.sha256) && licensed(siteCredit(c)), 'E_LICENSE', c.title);
  }
  requireField(!rejected.length, 'E_ADMISSION', rejected.join(' | '));
  return album;
}

async function verifyBytes(bytes, hash) {
  requireField(sha(bytes) === hash, 'E_HASH', hash);
  const image = sharp(bytes, { failOn: 'warning' });
  const { width, height, format } = await image.metadata();
  requireField(format === 'webp', 'E_FORMAT', hash);
  await image.stats();
  return { width, height, bytes: bytes.length };
}

// The legacy single-school catalog needs an explicit QID. Mixed deliveries carry one per row.
export async function convert(rows, { qid, names, cache, generatedAt = new Date().toISOString() }) {
  requireField(Array.isArray(rows), 'E_ARRAY', 'Expected an array');
  const groups = new Map();
  if (qid) groups.set(qid, []);
  for (const row of rows) {
    if (!row.qid && qid !== 'Q13371') throw new Error('E_ITEM_QID: legacy rows require explicit Q13371');
    const id = row.qid ?? qid;
    requireField(/^Q[1-9]\d*$/.test(id) && (!qid || id === qid), 'E_ITEM_QID', row.id);
    requireField(HASH_RE.test(row.hash), 'E_HASH', row.id);
    requireField(row.key === undefined || row.key === `${id}/${row.hash}.webp`, 'E_KEY', row.id);
    requireField(licensed(row) && row.licenseValid !== false, 'E_LICENSE', row.id);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(row);
  }
  const output = [];
  for (const [id, entries] of groups) {
    const unique = new Map();
    const credits = [];
    for (const row of entries) {
      const credit = creditOf({ ...row, sha256: row.hash, commonsPage: row.source });
      if (!credits.some(c => JSON.stringify(c) === JSON.stringify(credit))) credits.push(credit);
      const prior = unique.get(row.hash);
      if (prior) {
        requireField(prior.reviewed === row.reviewed, 'E_REVIEW_CONFLICT', row.hash);
        continue;
      }
      const size = await verifyBytes(await readFile(join(cache, row.hash + '.webp')), row.hash);
      unique.set(row.hash, { ...row, ...size });
    }
    const items = score([...unique.values()]).map(r => {
      const [zh, en, ja] = r.caption;
      const [topic, technical, composition, diversity] = r.parts ?? [];
      const missing = ['reviewedAt', 'reviewer', 'affiliationVerified', 'storageVerified', 'cdnVerified']
        .filter(k => r[k] == null);
      if (!r.parts) missing.push('score');
      return {
        qid: id, id: r.id, key: `${id}/${r.hash}.webp`, ...creditOf({ ...r, sha256: r.hash, commonsPage: r.source }),
        originalHash: r.originalHash, inputHash: r.inputHash, sourceUrl: r.url,
        locale: { zh, en, ja }, features: r.features, width: r.width, height: r.height, bytes: r.bytes,
        score: r.parts ? { total: r.total, topic, technical, composition, diversity } : null,
        flags: { lowScore: r.low, smallImage: r.small }, reviewed: r.reviewed,
        reviewedAt: r.reviewedAt ?? null, reviewer: r.reviewer ?? null,
        status: ['missing', 'suppressed'].includes(r.status) ? r.status : r.reviewed ? 'reviewed' : 'pending',
        affiliationVerified: r.affiliationVerified, storageVerified: r.storageVerified, cdnVerified: r.cdnVerified,
        missing,
      };
    });
    const album = { version: 'campus-album-v1', qid: id, schoolName: names.get(id), generatedAt,
      count: items.length, credits, items };
    output.push(validateAlbum(album, `${id}.json`));
  }
  return output;
}

export async function materialize(album, file, { cache, release, preview = false, store, receipts }) {
  validateAlbum(album, file);
  album = withReceipts(album, receipts);
  if (!preview) validateAlbum(album, file, true, receipts);
  const { qid } = album;
  const records = [];
  for (const item of album.items) {
    if (['missing', 'suppressed'].includes(item.status)) continue;
    const bytes = await readFile(join(cache, item.sha256 + '.webp'));
    const size = await verifyBytes(bytes, item.sha256);
    for (const [k, v] of Object.entries(size)) {
      requireField(item[k] === undefined || item[k] === v, 'E_DIMENSIONS', k);
    }
    const { width, height } = size;
    const { zh, en, ja } = item.locale;
    const total = item.score?.total ?? null;
    records.push({
      hash: item.sha256, width, height, caption: [zh, en, ja], total, parts: partsOf(item.score),
      low: total !== null && total < 70, small: Math.min(width, height) < 480 || Math.max(width, height) < 1024,
      credits: album.credits.filter(c => c.sha256 === item.sha256).map(siteCredit),
      ...(preview && qid === 'Q49108' && item.id === 4 && !item.affiliationVerified ? { affiliationPending: true } : {}),
    });
    const existing = await store.head(item.key);
    requireField(existing?.status !== 403, 'E_FORBIDDEN', item.key);
    if (existing?.sha256 !== item.sha256) await store.put(item.key, bytes);
    requireField((await store.head(item.key))?.sha256 === item.sha256, 'E_READBACK', item.key);
  }
  const manifest = buildManifest(qid, release, records, `/media/${release}/campus`);
  if (preview) {
    manifest.preview = true;
    manifest.verified = album.items.every(i => i.storageVerified && i.cdnVerified);
    manifest.pendingReview = album.items.some(i => !i.reviewed);
  }
  validateManifest(manifest, { qid, release, preview });
  return manifest;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const { values, positionals: [file] } = parseArgs({ allowPositionals: true, options: {
    receipts: { type: 'string', default: receiptRoot },
    raw: { type: 'boolean' }, qid: { type: 'string' }, cache: { type: 'string' },
    out: { type: 'string', default: 'archives/campus-v1' }, publish: { type: 'boolean' },
  } });
  const data = await readJson(file);
  async function validateInput(album, path) {
    validateAlbum(album, path);
    if (values.publish) {
      const receipts = await readReceipts(join(values.receipts, album.qid), album.qid, process.env.CAMPUS_RUN_ID);
      validateAlbum(withReceipts(album, receipts), path, true, receipts);
    }
  }
  if (values.raw) {
    const { release } = await readJson('src/data/catalog.json');
    const ranking = await readJson(`public/data/${release}/ranking.json`);
    const names = new Map(ranking.universities.map(u => [u.id, u.names.en]));
    const albums = await convert(data, { names, qid: values.qid, cache: values.cache });
    await mkdir(values.out, { recursive: true });
    for (const album of albums) {
      const path = join(values.out, album.qid + '.json');
      await validateInput(album, path);
      await writeFile(path, JSON.stringify(album, null, 2) + '\n');
      console.log(path, album.count, 'missing:', [...new Set(album.items.flatMap(i => i.missing))]);
    }
  } else {
    await validateInput(data, file);
    console.log(file, data.count, 'OK');
  }
}
