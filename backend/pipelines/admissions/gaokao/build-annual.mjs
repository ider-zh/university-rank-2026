#!/usr/bin/env node
/**
 * Parameterised annual gaokao.cn builder (once per year, idempotent by input fingerprint).
 *
 * Unlike build-lines.mjs / build-2025.mjs (one-off reproduction scripts pinned to exact
 * 2025/2026 audit counts), this builder:
 *   - takes any accepted year from the run whitelist (`accepted-<Y>.paths` / `.sha256`);
 *   - verifies SHA-256 of every accepted `rows.jsonl` (original or repair) and `partition.json` metadata;
 *   - uses the production shard encoding (`contracts/gaokao.mjs`), group linking (`groups.mjs`),
 *     display normalisation (`simplify-zh.mjs`) and school-province index (`school-provinces.mjs`);
 *   - records an annual ledger in `<processed-root>/annual-ledger.json` keyed by whitelist + roster
 *     fingerprint: re-running the same year with unchanged inputs skips work; changed inputs require
 *     explicit `--force`; partial output is written to a staging directory and atomically renamed;
 *   - optionally compares generated `gaokao-<Y>` directories against an existing site data directory
 *     (`--compare-ref <dir containing gaokao-<Y>>`) to prove lossless parity with published shards.
 *
 * Usage:
 *   node backend/pipelines/admissions/gaokao/build-annual.mjs \
 *     --root /data/unirank/state/gaokao-cn/raw/run-20261219 \
 *     --processed-root /data/unirank/state/gaokao-cn/processed \
 *     --years 2025,2026 [--batch gaokao-cn-20261219] [--force] [--compare-ref <dir>]
 */
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, mkdir, writeFile, rename, rm, readdir } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { columns, encodeRow } from '../../../../contracts/gaokao.mjs';
import { linkGroups } from './groups.mjs';
import { buildSchoolProvinces } from './school-provinces.mjs';
import { simplifyDisplay } from '../../publication/simplify-zh.mjs';

const BUILDER_ID = 'gaokao-annual/v1';
const SHARD_LIMIT = 8_000_000;
const DEFAULT_BATCH = 'gaokao-cn-20261219';
const kindFor = { province: 'institutions', special: 'majors' };
const records = { province: 'institution_province', special: 'major_special' };

const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const lines = bytes => bytes.toString('utf8').replace(/\r?\n$/, '').split(/\r?\n/).filter(s => s.length > 0);

function parseArgs(argv) {
  const args = { batch: DEFAULT_BATCH, force: false, compareRef: null };
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i];
    if (a === '--force') { args.force = true; continue; }
    if (a === '--root') args.root = argv[++i];
    else if (a === '--batch') args.batch = argv[++i];
    else if (a === '--processed-root') args.processedRoot = argv[++i];
    else if (a === '--years') args.years = argv[++i].split(',').map(s => Number(s.trim())).filter(Boolean);
    else if (a === '--compare-ref') args.compareRef = argv[++i];
    else throw new Error(`Unknown argument: ${a}`);
  }
  assert.ok(args.root, '--root is required');
  assert.ok(args.processedRoot, '--processed-root is required');
  assert.ok(Array.isArray(args.years) && args.years.length && args.years.every(Number.isInteger), '--years must list integer years');
  return args;
}

export function validateAnnualPartition(meta, repair, lineCount, dataset, year, schoolId) {
  assert.equal(meta.year, year);
  assert.equal(meta.dataset, dataset);
  assert.equal(meta.school_id, schoolId);
  if (repair || ['unstable', 'partial'].includes(meta.status)) {
    assert.ok(repair, `missing repair metadata for ${meta.dataset} school ${schoolId}`);
    assert.equal(repair.status, 'complete');
    assert.equal(repair.school_id, schoolId);
    assert.equal(repair.year, year);
    assert.equal(repair.unique, repair.original_num_found);
    assert.ok(Number.isInteger(repair.unique));
    assert.equal(lineCount, repair.unique);
    return 'repaired';
  }
  if (meta.status === 'empty') {
    assert.equal(lineCount, 0);
    assert.equal(meta.unique, 0);
    return 'empty';
  }
  assert.equal(meta.status, 'complete');
  assert.equal(meta.unique, meta.num_found);
  assert.equal(lineCount, meta.num_found);
  return 'complete';
}

// Same shard layout and string dictionary behaviour as build-lines.mjs.
export function appendAnnualRow(provinces, row, dataset, school, title, year, batch) {
  assert.equal(row.year, year);
  assert.equal(row.source, 'gaokao.cn');
  assert.equal(row.collection_batch, batch);
  assert.equal(row.dataset, dataset);
  assert.equal(row.record_type, records[dataset]);
  assert.equal(row.school_id, school);
  assert.ok(title, `Missing title for school ${school}`);
  const id = row.admission_province_id;
  assert.ok(Number.isInteger(id) && row.admission_province);
  if (!provinces.has(id)) {
    provinces.set(id, { id, name: row.admission_province, schools: {}, strings: new Map(), institutions: [], majors: [] });
  }
  const province = provinces.get(id);
  assert.equal(province.name, row.admission_province);
  province.schools[school] = title;
  province[kindFor[dataset]].push(encodeRow(row, columns[kindFor[dataset]], province.strings));
}

export function splitAnnualProvince(province, max = SHARD_LIMIT, prefix = '') {
  const { id, schools, strings, institutions, majors } = province;
  const body = JSON.stringify({
    id,
    schools: simplifyDisplay(schools),
    strings: simplifyDisplay([...strings.keys()]),
    institutions,
    majors,
  });
  const bytes = Buffer.byteLength(body);
  if (bytes <= max) {
    const file = prefix ? id + '-' + prefix + '.json' : id + '.json';
    return [{ file, body, bytes, ...(prefix && { schoolIds: Object.keys(schools) }) }];
  }
  assert.ok(Object.keys(schools).length > 1 && prefix.length < 64, 'Single school over size limit');
  const buckets = new Map();
  for (const [school, title] of Object.entries(schools)) {
    const key = digest(school).slice(0, prefix.length + 1);
    if (!buckets.has(key)) buckets.set(key, {});
    buckets.get(key)[school] = title;
  }
  return [...buckets].flatMap(([key, subset]) => splitAnnualProvince({
    id, strings, schools: subset,
    institutions: institutions.filter(([school]) => subset[school]),
    majors: majors.filter(([school]) => subset[school]),
  }, max, key));
}

async function readLedger(processedRoot) {
  try {
    return JSON.parse(await readFile(join(processedRoot, 'annual-ledger.json'), 'utf8'));
  } catch {
    return { schema: BUILDER_ID, years: {} };
  }
}

async function writeJsonAtomic(file, value) {
  const tmp = file + `.tmp-${process.pid}`;
  await writeFile(tmp, JSON.stringify(value, null, 2) + '\n');
  await rename(tmp, file);
}

async function isLedgerOutputIntact(processedRoot, entry) {
  if (!entry || entry.status !== 'complete' || !entry.files) return false;
  for (const [rel, sha] of Object.entries(entry.files)) {
    try {
      const raw = await readFile(join(processedRoot, entry.dir, rel));
      if (digest(raw) !== sha) return false;
    } catch {
      return false;
    }
  }
  return true;
}

export async function compareYearToReference(outDir, refDir) {
  const readJson = async f => JSON.parse(await readFile(f, 'utf8'));
  const index = await readJson(join(outDir, 'index.json'));
  const refIndex = await readJson(join(refDir, 'index.json'));
  assert.deepEqual(index.year, refIndex.year);
  assert.equal(index.provinces.length, refIndex.provinces.length, 'province count differs');
  const refProv = new Map(refIndex.provinces.map(p => [p.id, p]));
  let filesChecked = 0;
  for (const p of index.provinces) {
    const rp = refProv.get(p.id);
    assert.ok(rp, `province ${p.id} missing in reference`);
    for (const key of ['name', 'schools', 'institutions', 'majors']) assert.deepEqual(p[key], rp[key], `index province ${p.id} ${key}`);
    assert.deepEqual(p.files.map(f => f.file), rp.files.map(f => f.file), `province ${p.id} shard filenames`);
    for (const f of p.files) {
      const a = await readJson(join(outDir, f.file));
      const b = await readJson(join(refDir, f.file));
      assert.deepEqual({ id: a.id, schools: a.schools, strings: a.strings, institutions: a.institutions, majors: a.majors },
        { id: b.id, schools: b.schools, strings: b.strings, institutions: b.institutions, majors: b.majors },
        `shard content mismatch ${f.file}`);
      filesChecked++;
    }
  }
  const spA = await readJson(join(outDir, 'school-provinces.json'));
  const spB = await readJson(join(refDir, 'school-provinces.json'));
  assert.deepEqual(spA.schools, spB.schools, 'school-provinces mapping differs');
  return { shardsCompared: filesChecked, provincesCompared: index.provinces.length, schoolProvincesEqual: true };
}

export async function buildYear(options, year) {
  const { root, batch, processedRoot, force, compareRef } = options;
  const batchDir = join(root, 'full', 'batches', batch);
  const pathsBuf = await readFile(join(root, `accepted-${year}.paths`));
  const hashesBuf = await readFile(join(root, `accepted-${year}.sha256`));
  const csvBuf = await readFile(join(root, 'schools.csv'));
  const whitelistSha256 = digest(pathsBuf);
  const hashesSha256 = digest(hashesBuf);
  const schoolsSha256 = digest(csvBuf);
  const fingerprint = digest(Buffer.from(JSON.stringify({ builder: BUILDER_ID, year, batch, whitelistSha256, hashesSha256, schoolsSha256 })));

  await mkdir(processedRoot, { recursive: true });
  const ledger = await readLedger(processedRoot);
  const prev = ledger.years[String(year)];
  if (!force && prev && prev.fingerprint === fingerprint && await isLedgerOutputIntact(processedRoot, prev)) {
    let comparison = null;
    if (compareRef) comparison = await compareYearToReference(join(processedRoot, prev.dir), join(compareRef, `gaokao-${year}`));
    return { year, skipped: true, reason: 'already_processed_same_fingerprint', fingerprint, dir: prev.dir, comparison };
  }
  if (!force && prev && prev.status === 'complete' && prev.fingerprint !== fingerprint) {
    throw new Error(`Year ${year} already processed with a different input fingerprint; review and pass --force to rebuild`);
  }

  const paths = lines(pathsBuf);
  const hashes = new Map(lines(hashesBuf).map(h => [h.slice(66), h.slice(0, 64)]));
  assert.equal(new Set(paths).size, paths.length, 'duplicate accepted paths');
  const csvLines = lines(csvBuf);
  const titles = new Map();
  for (const line of csvLines.slice(1)) {
    const comma = line.indexOf(',');
    assert.ok(comma > 0, `malformed schools.csv line: ${line}`);
    titles.set(line.slice(0, comma), line.slice(comma + 1));
  }
  assert.equal(titles.size, csvLines.length - 1, 'duplicate school_id in schools.csv');

  const provinces = new Map();
  const matchStats = {};
  let repairs = 0, empties = 0, completes = 0;
  const partitionRe = new RegExp(`^parts/(province|special)/school-(\\d+)/year-(${year})/(repair/)?rows\\.jsonl$`);
  const started = Date.now();

  for (let offset = 0; offset < paths.length; offset += 12) {
    const chunks = await Promise.all(paths.slice(offset, offset + 12).map(async (rel, index) => {
      const match = partitionRe.exec(rel);
      assert.ok(match, `unexpected path in accepted-${year}.paths: ${rel}`);
      const [, dataset, idStr, , repaired] = match;
      const expectedSha = hashes.get(rel);
      assert.ok(expectedSha, `missing sha256 for ${rel}`);
      const folder = join(batchDir, 'parts', dataset, `school-${idStr}`, `year-${year}`);
      const meta = JSON.parse(await readFile(join(folder, 'partition.json'), 'utf8'));
      const needsRepair = Boolean(repaired) || ['unstable', 'partial'].includes(meta.status);
      const repair = needsRepair ? JSON.parse(await readFile(join(folder, 'repair', 'repair.json'), 'utf8')) : null;
      const rawRel = needsRepair && !repaired
        ? `parts/${dataset}/school-${idStr}/year-${year}/repair/rows.jsonl`
        : rel;
      const repairSha = hashes.get(rawRel);
      const bytes = await readFile(join(batchDir, rawRel));
      if (repairSha) assert.equal(digest(bytes), repairSha, `sha256 mismatch ${rawRel}`);
      else assert.equal(digest(bytes), expectedSha, `sha256 mismatch ${rel}`);
      const rowLines = lines(bytes);
      const statusKind = validateAnnualPartition(meta, repair, rowLines.length, dataset, year, Number(idStr));
      return { rowLines, path: rel, dataset, id: Number(idStr), idStr, meta, statusKind };
    }));
    for (const { rowLines, path, dataset, id, idStr, meta, statusKind } of chunks) {
      if (statusKind === 'repaired') repairs++;
      else if (statusKind === 'empty') empties++;
      else completes++;
      const seen = new Set();
      for (const line of rowLines) {
        const row = JSON.parse(line);
        assert.ok(row.dedup_key && !seen.has(row.dedup_key), `duplicate dedup_key in ${path}`);
        seen.add(row.dedup_key);
        row.source_line = seen.size;
        appendAnnualRow(provinces, row, dataset, id, titles.get(idStr), year, batch);
      }
    }
    if (offset % 1200 === 0) console.log(`year=${year} partitions ${offset}/${paths.length}`);
  }

  const staging = join(processedRoot, `.staging-gaokao-${year}-${process.pid}`);
  const target = join(processedRoot, `gaokao-${year}`);
  await rm(staging, { recursive: true, force: true });
  await mkdir(staging, { recursive: true });
  const auditDir = join(processedRoot, 'group-audit', String(year));
  await mkdir(auditDir, { recursive: true });

  const index = {
    version: batch, year, generatedAt: new Date().toISOString(), builder: BUILDER_ID,
    whitelistSha256, hashesSha256, schoolsSha256, columns, provinces: [],
  };
  const filesMap = {};
  for (const p of [...provinces.values()].sort((a, b) => a.id - b.id)) {
    const audit = linkGroups(p, year);
    for (const [, , status] of audit) matchStats[status] = (matchStats[status] || 0) + 1;
    await writeJsonAtomic(join(auditDir, p.id + '.json'), audit);
    const files = [];
    for (const { body, ...file } of splitAnnualProvince(p)) {
      await writeFile(join(staging, file.file), body);
      filesMap[file.file] = digest(Buffer.from(body));
      files.push(file);
    }
    index.provinces.push({
      id: p.id, name: p.name, schools: new Set(p.institutions.map(row => row[0])).size,
      institutions: p.institutions.length, majors: p.majors.length, files,
    });
  }
  const indexText = JSON.stringify(index, null, 2) + '\n';
  await writeFile(join(staging, 'index.json'), indexText);
  filesMap['index.json'] = digest(Buffer.from(indexText));
  await buildSchoolProvinces(staging);
  filesMap['school-provinces.json'] = digest(await readFile(join(staging, 'school-provinces.json')));

  await rm(target, { recursive: true, force: true });
  await rename(staging, target);

  const totalInstitutions = index.provinces.reduce((s, p) => s + p.institutions, 0);
  const totalMajors = index.provinces.reduce((s, p) => s + p.majors, 0);
  const entry = {
    status: 'complete', fingerprint, builder: BUILDER_ID, batch, year,
    dir: `gaokao-${year}`, completedAt: new Date().toISOString(),
    whitelistSha256, hashesSha256, schoolsSha256,
    partitions: { total: paths.length, complete: completes, repaired: repairs, empty: empties },
    counts: { provinces: index.provinces.length, institutions: totalInstitutions, majors: totalMajors },
    groupMatchStats: matchStats,
    elapsedMs: Date.now() - started,
    files: filesMap,
  };
  let comparison = null;
  if (compareRef) comparison = await compareYearToReference(target, join(compareRef, `gaokao-${year}`));
  entry.comparison = comparison;

  ledger.years[String(year)] = entry;
  await writeJsonAtomic(join(processedRoot, 'annual-ledger.json'), ledger);
  await writeJsonAtomic(join(target, 'annual-report.json'), entry);
  return { year, skipped: false, dir: entry.dir, partitions: entry.partitions, counts: entry.counts, groupMatchStats: matchStats, comparison, elapsedMs: entry.elapsedMs };
}

async function buildAdmissionsDirectory(processedRoot) {
  // Merge school titles across all gaokao-<Y> directories built in processedRoot (directory of Chinese schools).
  const entries = await readdir(processedRoot);
  const years = entries.filter(e => /^gaokao-\d{4}$/.test(e)).map(e => Number(e.slice(7))).sort((a, b) => a - b);
  const directory = {};
  for (const y of years) {
    const idx = JSON.parse(await readFile(join(processedRoot, `gaokao-${y}`, 'index.json'), 'utf8'));
    for (const p of idx.provinces) {
      for (const f of p.files) {
        const shard = JSON.parse(await readFile(join(processedRoot, `gaokao-${y}`, f.file), 'utf8'));
        for (const [code, title] of Object.entries(shard.schools)) {
          directory[code] ??= title;
          assert.equal(directory[code], title, `title mismatch across years for school ${code}`);
        }
      }
    }
  }
  const ordered = Object.fromEntries(Object.keys(directory).sort((a, b) => Number(a) - Number(b)).map(k => [k, directory[k]]));
  await writeJsonAtomic(join(processedRoot, 'admissions-schools.json'), ordered);
  return { years, schools: Object.keys(ordered).length };
}

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = parseArgs(process.argv);
  const results = [];
  for (const year of args.years) {
    const res = await buildYear(args, year);
    console.log(JSON.stringify(res));
    results.push(res);
  }
  const dirInfo = await buildAdmissionsDirectory(args.processedRoot);
  console.log(JSON.stringify({ admissionsDirectory: dirInfo }));
}
