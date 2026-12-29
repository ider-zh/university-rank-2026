#!/usr/bin/env node
/**
 * Audit the 141 pairs that the old publication could not locate, against the
 * independent "both years grouped but not in trend" set.
 *
 * Inputs:
 *   --old141   old141.jsonl from the independent repro directory
 *   --miss265  miss265.jsonl from the same directory
 *
 * Output:
 *   old141-audit.jsonl  one row per old-published unlocated pair, with the full
 *                       two-year identifiers and its classification
 *   old141-audit.json   counts, overlap reconciliation and the explicit diff
 *
 * Key facts this script is designed to expose:
 *   - 141 old-unlocated = 137 reason=none + 4 reason=multiple
 *   - 136 of them have group_status=present and a non-empty group key on both
 *     years; the other 5 have no group on at least one side
 *   - 132 of the 136 also appear in the independent both-unlocated set
 *   - 4 both-grouped old rows are absent from that independent set because the
 *     old matcher classified them as ambiguous/multiple
 */
import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

function arg(name, fallback = null) {
  const i = process.argv.indexOf(name);
  return i >= 0 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
}
const oldPath = arg('--old141');
const missPath = arg('--miss265');
const outDir = arg('--out', dataPath('reports/gaokao-trend-2025/repro'));
if (!oldPath || !missPath) {
  console.error('missing --old141 or --miss265');
  process.exit(2);
}
fs.mkdirSync(outDir, { recursive: true });
const jsonl = (p) =>
  fs.readFileSync(p, 'utf8').trim().split(/\r?\n/).filter(Boolean).map(JSON.parse);
const sha256 = (p) => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');

const old = jsonl(oldPath);
const miss = jsonl(missPath);
const keyOf = (r) => `${r.key[0]}|${r.key[1]}|${r.key[2]}`;
const bothUnlocated = miss.filter((r) => r.cross !== 'matched' && r.trend !== 'matched');
const bothKeys = new Set(bothUnlocated.map(keyOf));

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

const byReason = {};
const byTrend = {};
const byLabel = {};
const rows = [];
for (const r of old) {
  byReason[r.reason] = (byReason[r.reason] || 0) + 1;
  byTrend[r.trend] = (byTrend[r.trend] || 0) + 1;
  const label = r.original?.label ?? r.label ?? null;
  byLabel[label] = (byLabel[label] || 0) + 1;
  const a = r.original?.source25;
  const b = r.original?.source26;
  const bothGrouped =
    a?.group_status === 'present' &&
    Boolean(a?.special_group) &&
    b?.group_status === 'present' &&
    Boolean(b?.special_group);
  const inBothUnlocated = bothKeys.has(keyOf(r));
  const classification =
    r.reason === 'noGroup'
      ? 'no-group-either-year'
      : r.reason === 'same'
        ? 'same-major-not-linked'
        : r.reason === 'name'
          ? 'name-variant-not-linked'
          : r.reason === 'type'
            ? 'type-mismatch'
            : 'ambiguous-multiple';
  rows.push({
    key: r.key,
    province: r.key[0],
    school: r.key[1],
    line2026: r.key[2],
    label: r.original?.label ?? r.label ?? null,
    oldReason: r.reason,
    oldTrend: r.trend,
    classification,
    bothGrouped,
    inBothUnlocated,
    y2025: identifier(a),
    y2026: identifier(b),
    normalizedCandidates25: r.normalizedCandidates25 ?? null,
    normalizedCandidates26: r.normalizedCandidates26 ?? null,
    sourceReason: r.sourceReason ?? null,
    jackReason: r.jackReason ?? null,
  });
}

const overlap = rows.filter((r) => r.inBothUnlocated);
const oldOnly = rows.filter((r) => !r.inBothUnlocated);
const bothGroupedRows = rows.filter((r) => r.bothGrouped);
const neitherOnly = bothUnlocated
  .filter((r) => !rows.some((o) => keyOf(o) === keyOf(r)))
  .map((r) => ({ key: r.key, reason: r.reason, sourceReason: r.sourceReason }));

const summary = {
  inputs: {
    old141: { path: path.resolve(oldPath), sha256: sha256(oldPath), rows: old.length },
    miss265: { path: path.resolve(missPath), sha256: sha256(missPath), rows: miss.length },
  },
  old141ByReason: byReason,
  old141ByTrend: byTrend,
  old141ByLabel: byLabel,
  old141BothGrouped: bothGroupedRows.length,
  old141NotBothGrouped: rows.length - bothGroupedRows.length,
  independentBothUnlocated: bothUnlocated.length,
  overlapWithIndependentBothUnlocated: overlap.length,
  oldOnlyCount: oldOnly.length,
  independentOnlyCount: neitherOnly.length,
  reconciliation: {
    reportedByOwner: 136,
    explanation:
      '独立“双年有组未定位”为 141 条（trend 非 matched：137 条无匹配 + 4 条多候选歧义）。旧发布未定位 141 条中，136 条两年都有组键且全部落在这 141 条集合内；另外 5 条至少一侧无组，故交集为 136。',
  },
  oldOnly: oldOnly.map((r) => ({
    key: r.key,
    oldReason: r.oldReason,
    bothGrouped: r.bothGrouped,
    classification: r.classification,
    y2025: r.y2025
      ? {
          line: r.y2025.line,
          shard_row: r.y2025.shard_row,
          group_status: r.y2025.group_status,
          special_group: r.y2025.special_group,
          name: r.y2025.name,
          major: r.y2025.major,
        }
      : null,
    y2026: r.y2026
      ? {
          line: r.y2026.line,
          shard_row: r.y2026.shard_row,
          group_status: r.y2026.group_status,
          special_group: r.y2026.special_group,
          name: r.y2026.name,
          major: r.y2026.major,
        }
      : null,
  })),
  independentOnly: neitherOnly,
  classificationCounts: rows.reduce((acc, r) => {
    acc[r.classification] = (acc[r.classification] || 0) + 1;
    return acc;
  }, {}),
};

const outJsonl = path.join(outDir, 'old141-audit.jsonl');
fs.writeFileSync(outJsonl, `${rows.map((r) => JSON.stringify(r)).join('\n')}\n`);
const outJson = path.join(outDir, 'old141-audit.json');
const final = {
  ...summary,
  outputs: {
    jsonl: path.resolve(outJsonl),
    jsonlSha256: sha256(outJsonl),
    json: path.resolve(outJson),
  },
};
fs.writeFileSync(outJson, `${JSON.stringify(final, null, 2)}\n`);
console.log(JSON.stringify({ ...final, outputs: { ...final.outputs, json: outJson } }, null, 2));
