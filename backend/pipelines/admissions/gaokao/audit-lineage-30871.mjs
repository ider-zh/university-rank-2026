#!/usr/bin/env node
/**
 * Freeze the complete two-year identifiers for the independent 30,871 pair set.
 *
 * Input is the independent ledger (one JSON object per candidate pair). We keep
 * only pairs where both years have group_status=present and a non-empty group
 * key, which is exactly the independent 30,871 set. Each output row stores the
 * full locator and the source fields needed to re-fetch both rows without
 * relying on a bare line number:
 *
 *   path, line, shard, shard_row, batch, subject, type, group_status,
 *   special_group, name, requirement, min, rank, major, code, ids,
 *   major_req, campus, campus_text, group_path, group_lines[]
 *
 * Usage:
 *   node backend/pipelines/admissions/gaokao/audit-lineage-30871.mjs \
 *     --ledger private/gaokao-repro/ledger.jsonl \
 *     --out reports/gaokao-trend-2025/repro
 */
import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import crypto from 'node:crypto';

function arg(name, fallback = null) {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}

const ledgerPath = arg('--ledger');
if (!ledgerPath) {
  console.error('missing --ledger <ledger.jsonl>');
  process.exit(2);
}
const outDir = arg('--out', dataPath('reports/gaokao-trend-2025/repro'));
fs.mkdirSync(outDir, { recursive: true });

const sha256 = (file) =>
  crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');

function identifier(s) {
  if (!s) return null;
  return {
    path: s.path ?? null,
    line: s.line ?? null,
    shard: s.shard ?? null,
    shard_row: s.shard_row ?? null,
    batch: s.batch ?? null,
    subject: s.subject ?? null,
    type: s.type ?? null,
    group_status: s.group_status ?? null,
    special_group: s.special_group ?? null,
    name: s.name ?? null,
    requirement: s.requirement ?? null,
    min: s.min ?? null,
    rank: s.rank ?? null,
    major: s.major ?? null,
    code: s.code ?? null,
    ids: s.ids ?? null,
    major_req: s.major_req ?? null,
    campus: s.campus ?? null,
    campus_text: s.campus_text ?? null,
    group_path: s.group_path ?? null,
    group_lines: Array.isArray(s.lines) ? s.lines : [],
  };
}

const outPath = path.join(outDir, 'pair-lineage-30871.jsonl');
const tmpPath = `${outPath}.tmp`;
const out = fs.createWriteStream(tmpPath, { encoding: 'utf8' });
const rl = readline.createInterface({
  input: fs.createReadStream(ledgerPath, { encoding: 'utf8' }),
  crlfDelay: Infinity,
});

const summary = {
  source: path.resolve(ledgerPath),
  sourceSha256: sha256(ledgerPath),
  sourceRows: 0,
  selected: 0,
  skipped: 0,
  byLabel: {},
  byProvince: {},
  duplicateKeys: 0,
  missingLocator: 0,
  missing2025Line: 0,
  missing2025ShardRow: 0,
  missing2026Line: 0,
  missing2026ShardRow: 0,
  groupLineMissing: 0,
};
const keys = new Set();
const pending = [];

for await (const line of rl) {
  if (!line.trim()) continue;
  summary.sourceRows += 1;
  const r = JSON.parse(line);
  const a = r.source25;
  const b = r.source26;
  const both =
    a?.group_status === 'present' &&
    a?.special_group &&
    b?.group_status === 'present' &&
    b?.special_group;
  if (!both) {
    summary.skipped += 1;
    continue;
  }
  const key = `${r.province}|${r.school}|${b.line}`;
  if (keys.has(key)) summary.duplicateKeys += 1;
  keys.add(key);

  const oa = identifier(a);
  const ob = identifier(b);
  for (const [tag, x] of [['2025', oa], ['2026', ob]]) {
    if (x.line == null || x.path == null) {
      summary.missingLocator += 1;
    }
    if (x.line == null) summary[`missing${tag}Line`] += 1;
    if (x.shard_row == null) summary[`missing${tag}ShardRow`] += 1;
  }
  if (!oa.group_lines.length || !ob.group_lines.length) summary.groupLineMissing += 1;

  const row = {
    pair: r.pair,
    school: r.school,
    province: r.province,
    label: r.label,
    y2025: oa,
    y2026: ob,
  };
  summary.selected += 1;
  summary.byLabel[r.label] = (summary.byLabel[r.label] || 0) + 1;
  summary.byProvince[r.province] = (summary.byProvince[r.province] || 0) + 1;
  pending.push(JSON.stringify(row));
  if (pending.length >= 500) {
    out.write(`${pending.join('\n')}\n`);
    pending.length = 0;
  }
}
if (pending.length) out.write(`${pending.join('\n')}\n`);
await new Promise((resolve, reject) => out.end((err) => (err ? reject(err) : resolve())));
fs.renameSync(tmpPath, outPath);

summary.output = path.resolve(outPath);
summary.outputBytes = fs.statSync(outPath).size;
summary.outputSha256 = sha256(outPath);
summary.expected = 30871;
summary.matchesExpected = summary.selected === summary.expected;
fs.writeFileSync(
  path.join(outDir, 'pair-lineage-30871.summary.json'),
  `${JSON.stringify(summary, null, 2)}\n`,
);
console.log(JSON.stringify(summary, null, 2));
if (!summary.matchesExpected) process.exit(1);
