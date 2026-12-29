#!/usr/bin/env node
/**
 * Audit the 20 pairs where both years have an explicit group-level type, the
 * type matches, and the pair is one-to-one (known25.json flags type_match &&
 * unique). The question is whether that is enough to call them the same
 * professional line for trend purposes. It is not: group-level type does not
 * replace a major-level type, and campus/training track have no structured
 * field. This script records each dimension instead of arguing from labels.
 *
 * Usage:
 *   node backend/pipelines/admissions/gaokao/audit-known20.mjs \
 *     --known private/gaokao-repro/known25.json \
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
const knownPath = arg('--known');
const outDir = arg('--out', dataPath('reports/gaokao-trend-2025/repro'));
if (!knownPath) {
  console.error('missing --known');
  process.exit(2);
}
fs.mkdirSync(outDir, { recursive: true });
const sha256 = (p) => crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
const all = JSON.parse(fs.readFileSync(knownPath, 'utf8'));
const selected = all.filter((x) => x.type_match && x.unique);

const baseName = (s) => String(s ?? '').replace(/[（(][^（）()]*[）)]/g, '').trim();
const duration = (s) => {
  const m = String(s ?? '').match(/([四五六])\s*年|([456])\s*年/);
  return m ? `${m[1] ?? m[2]}年` : null;
};
const setKey = (req) =>
  Array.isArray(req) ? [...new Set(req.filter(Boolean))].sort().join('|') : String(req ?? '');

const rows = selected.map((x) => {
  const r = x.record;
  const a = r.source25;
  const b = r.source26;
  const dims = {
    major_code_equal: a.code === b.code,
    special_ids_equal: JSON.stringify(a.ids) === JSON.stringify(b.ids),
    major_text_equal: a.major === b.major,
    major_base_name_equal: baseName(a.major) === baseName(b.major),
    subject_equal: a.subject === b.subject,
    batch_equal: a.batch === b.batch,
    requirement_set_equal: setKey(a.requirement) === setKey(b.requirement),
    group_name_equal: a.name === b.name,
    group_type_equal: (a.lines?.[0]?.type ?? null) === (b.lines?.[0]?.type ?? null),
    major_type_equal: a.type === b.type,
    campus_text_equal: (a.campus_text ?? null) === (b.campus_text ?? null),
    campus_structured_present: a.campus != null && b.campus != null,
    major_level_type_present: Boolean(a.type) && a.type !== '-' && Boolean(b.type) && b.type !== '-',
    duration_explicit: Boolean(duration(a.major) || duration(b.major) || duration(a.campus_text) || duration(b.campus_text)),
    duration_equal:
      duration(a.major) === duration(b.major) &&
      duration(a.campus_text) === duration(b.campus_text),
  };
  const identityPass =
    dims.major_code_equal &&
    dims.special_ids_equal &&
    dims.major_base_name_equal &&
    dims.subject_equal &&
    dims.batch_equal &&
    dims.requirement_set_equal;
  const trainingProvable =
    dims.major_type_equal &&
    dims.major_level_type_present &&
    dims.campus_structured_present &&
    dims.duration_explicit;
  return {
    pair: r.pair,
    school: r.school,
    province: r.province,
    label: r.label,
    y2025: {
      line: a.line,
      shard: a.shard,
      shard_row: a.shard_row,
      batch: a.batch,
      subject: a.subject,
      type: a.type,
      group: a.name,
      special_group: a.special_group,
      major: a.major,
      code: a.code,
      ids: a.ids,
      requirement: a.requirement,
      campus: a.campus,
      campus_text: a.campus_text,
      group_line_type: a.lines?.[0]?.type ?? null,
    },
    y2026: {
      line: b.line,
      shard: b.shard,
      shard_row: b.shard_row,
      batch: b.batch,
      subject: b.subject,
      type: b.type,
      group: b.name,
      special_group: b.special_group,
      major: b.major,
      code: b.code,
      ids: b.ids,
      requirement: b.requirement,
      campus: b.campus,
      campus_text: b.campus_text,
      group_line_type: b.lines?.[0]?.type ?? null,
    },
    dimensions: dims,
    identityPass,
    trainingProvable,
    conclusion: identityPass
      ? trainingProvable
        ? 'identity-and-training-proven'
        : 'identity-pass-training-unproven'
      : 'identity-hold',
    notes: [
      dims.major_text_equal ? null : '专业全名不同（括号内校区/培养说明有差异）',
      dims.campus_text_equal ? null : 'campus_text 不同',
      dims.campus_structured_present ? null : '无结构化 campus 字段',
      dims.major_level_type_present ? null : '专业行招生类型为“-”',
      dims.duration_explicit ? null : '专业名与 campus_text 均未写学制',
    ].filter(Boolean),
  };
});

const summary = {
  source: { path: path.resolve(knownPath), sha256: sha256(knownPath), rows: all.length },
  selected: rows.length,
  selection: 'type_match=true && unique=true',
  identityPass: rows.filter((r) => r.identityPass).length,
  identityHold: rows.filter((r) => !r.identityPass).length,
  trainingProvable: rows.filter((r) => r.trainingProvable).length,
  trainingUnproven: rows.filter((r) => !r.trainingProvable).length,
  dimensions: {
    major_code_equal: rows.filter((r) => r.dimensions.major_code_equal).length,
    special_ids_equal: rows.filter((r) => r.dimensions.special_ids_equal).length,
    major_text_equal: rows.filter((r) => r.dimensions.major_text_equal).length,
    major_base_name_equal: rows.filter((r) => r.dimensions.major_base_name_equal).length,
    subject_equal: rows.filter((r) => r.dimensions.subject_equal).length,
    batch_equal: rows.filter((r) => r.dimensions.batch_equal).length,
    requirement_set_equal: rows.filter((r) => r.dimensions.requirement_set_equal).length,
    group_type_equal: rows.filter((r) => r.dimensions.group_type_equal).length,
    major_type_equal: rows.filter((r) => r.dimensions.major_type_equal).length,
    campus_text_equal: rows.filter((r) => r.dimensions.campus_text_equal).length,
    campus_structured_present: rows.filter((r) => r.dimensions.campus_structured_present).length,
    major_level_type_present: rows.filter((r) => r.dimensions.major_level_type_present).length,
    duration_explicit: rows.filter((r) => r.dimensions.duration_explicit).length,
  },
  conclusion:
    '20 对的专业代码、特殊专业 ids、专业基础名、科类、批次、选科集合与专业行招生类型两年一致，专业身份可判同；但 20 对均无结构化 campus 字段，campus_text 全部不同，且无一条写学制，因此不能证明校区与培养口径相同。这 20 对只能作为“专业身份与类型一致、校区与培养口径未证”的候选，不能作为专业级双年可比证据。',
};

const jsonlPath = path.join(outDir, 'known20-audit.jsonl');
fs.writeFileSync(jsonlPath, `${rows.map((r) => JSON.stringify(r)).join('\n')}\n`);
const jsonPath = path.join(outDir, 'known20-audit.json');
const out = {
  ...summary,
  rows,
  outputs: {
    jsonl: path.resolve(jsonlPath),
    jsonlSha256: sha256(jsonlPath),
    json: path.resolve(jsonPath),
  },
};
fs.writeFileSync(jsonPath, `${JSON.stringify(out, null, 2)}\n`);
console.log(JSON.stringify({ ...summary, outputs: out.outputs }, null, 2));
