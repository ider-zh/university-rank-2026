#!/usr/bin/env node
/**
 * Rebuild the requirement-mismatch attachment from the independent repro run.
 *
 * The old attachment (excluded-requirement-17.json, commit 1fb1a5d) contained
 * only substantive differences found by the old matcher. The rerun starts from
 * the raw requirement arrays and yields 24 rows. Some of those are the same
 * subject set written in a different order; those are marked order_only and
 * are not evidence of a changed requirement. The old file stays in place as
 * history; this file supersedes it for current use.
 *
 * Usage:
 *   node backend/pipelines/admissions/gaokao/update-excluded-24.mjs \
 *     --req private/gaokao-repro/req24.jsonl \
 *     --out reports/gaokao-trend-2025/repro
 */
import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

function arg(name, fallback = null) {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const reqPath = arg('--req');
const outDir = arg('--out', dataPath('reports/gaokao-trend-2025/repro'));
if (!reqPath) {
  console.error('missing --req');
  process.exit(2);
}
fs.mkdirSync(outDir, { recursive: true });
const sha256 = (p) => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const rows = fs
  .readFileSync(reqPath, 'utf8')
  .trim()
  .split(/\r?\n/)
  .filter(Boolean)
  .map(JSON.parse);

const tokens = (req) => {
  const out = new Set();
  for (const raw of Array.isArray(req) ? req : []) {
    let s = String(raw ?? '').trim();
    if (!s || s === '0') continue;
    s = s.replace(/[（(][^（）()]*[）)]/g, '').trim();
    if (/^\d+(,\d+)*$/.test(s)) {
      s.split(',').forEach((x) => out.add(x.trim()));
    } else {
      s.split(/[、,，]/).forEach((x) => out.add(x.trim()));
    }
  }
  return [...out].filter(Boolean).sort();
};
const tokenKey = (req) => tokens(req).join('|');
const orderOnly = (a, b) => tokenKey(a) === tokenKey(b);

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
    campus_text: s.campus_text ?? null,
    group_lines: Array.isArray(s.lines) ? s.lines : [],
  };
}

const items = rows.map((r) => {
  const sameSet = orderOnly(r.source25?.requirement, r.source26?.requirement);
  return {
    pair: r.pair,
    school: r.school,
    province: r.province,
    label: r.label,
    diffType: sameSet ? 'order_only' : 'substantive',
    y2025: identifier(r.source25),
    y2026: identifier(r.source26),
    normalizedTokens2025: tokens(r.source25?.requirement),
    normalizedTokens2026: tokens(r.source26?.requirement),
    sourceReason: r.sourceReason ?? null,
    jackReason: r.jackReason ?? null,
    note: sameSet
      ? '同一选科集合的不同书写顺序，不构成选科要求变化。'
      : '选科集合不同，构成实质差异。',
  };
});

const summary = {
  version: 2,
  supersedes: 'excluded-requirement-17.json',
  supersedesNote:
    '旧 17 条来自 1fb1a5d 的精确字符串比较，只保留实质差异；本文件从独立复跑 req24.jsonl 的原始 requirement 数组重建，共 24 条，其中同一集合仅顺序不同的条目单列，不能当作选科变化。旧文件保留不删，本文件为当前附件。',
  method:
    '按选科要求数组展开为科目与代码集合：中文按“、/，”切分，纯代码串按逗号切分；集合相同仅顺序不同记为 order_only，集合不同记为 substantive。',
  source: { path: path.resolve(reqPath), sha256: sha256(reqPath), rows: rows.length },
  counts: {
    total: items.length,
    substantive: items.filter((i) => i.diffType === 'substantive').length,
    orderOnly: items.filter((i) => i.diffType === 'order_only').length,
    groupMin: items.filter((i) => i.label === 'group-min').length,
    majorLine: items.filter((i) => i.label === 'major-line').length,
  },
  items,
};
const outPath = path.join(outDir, 'excluded-requirement-24.json');
fs.writeFileSync(outPath, `${JSON.stringify(summary, null, 2)}\n`);
const notePath = path.join(outDir, 'excluded-requirement-17.SUPERSEDED.md');
fs.writeFileSync(
  notePath,
  [
    '# excluded-requirement-17.json 已被取代',
    '',
    '- 旧文件保留在原处，作为 1fb1a5d 的历史证据，不删除、不覆盖。',
    '- 现行附件为 `excluded-requirement-24.json`，由独立复跑 `req24.jsonl` 重建。',
    '- 24 条是原始选科要求数组逐项比较的全部差异；其中同一集合仅书写顺序不同的条目已标记 `order_only`，不构成选科变化。',
    '- 旧 17 条只含实质差异，故不应再用 17 条作为总数。',
    '',
  ].join('\n'),
);
console.log(
  JSON.stringify(
    { ...summary.counts, output: path.resolve(outPath), sha256: sha256(outPath), note: notePath },
    null,
    2,
  ),
);
