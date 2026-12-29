// Offline audit of the published 2025 -> 2026 strict pairs.
//
// Answers three questions from the owner before any front-end trend work:
//   1. Is each 2026 major score the group minimum copied across its group, or a
//      major-specific minimum? 2026 ships the group line in its institutions
//      table, so every row can be compared. 2025 ships no group table, so only
//      within-group spread is observable there.
//   2. Does a conservative campus normalisation (same name, generic prefix,
//      spacing or punctuation removed) recover pairs without merging distinct
//      campuses, and does it ever introduce ambiguity?
//   3. Do the published pairs reproduce from the source files?
//
// Matching itself stays in trend-2025.mjs so the audited set is exactly the
// published 71,438. This script only annotates and re-verifies it.

import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { decodeRows } from '../../../../contracts/gaokao.mjs';
import {
  DEFAULT_RUN_ROOT, MANIFEST_SHA256, classify, index2025, load2025, load2026, normalize2025,
} from './trend-2025.mjs';

const DATA_DIR = dataPath('public/data/gaokao-2026');
const OUT_DIR = dataPath('reports/gaokao-trend-2025');
const BATCH_ROOT = path.join(DEFAULT_RUN_ROOT, 'full', 'batches', 'gaokao-cn-20261219');

const clean = value => String(value ?? '').trim();

// Generic location prefixes, spacing and punctuation only. The campus name is
// kept, so "雅安校区" never becomes "成都校区".
export function normalizeCampus(raw) {
  return clean(raw)
    .replace(/\s+/g, '')
    .replace(/[（）()【】\[\]·、,，。;；:：]/g, '')
    .replace(/^(办学地点|第一年在|第一学年在|在|于)/, '');
}

const addTo = (map, key, value) => {
  const list = map.get(key);
  if (list) list.push(value);
  else map.set(key, [value]);
};

function label2026(row) {
  if (row.groupSize < 2) return 'single-major';
  if (row.groupLineAmbiguous) return 'group-line-ambiguous';
  if (row.groupLine === null) return 'group-line-missing';
  if (row.score === null) return 'no-score';
  if (row.score === row.groupLine) return 'group-equal';
  if (row.score > row.groupLine) return 'major-above';
  return 'below-line';
}

function label2025(meta, score) {
  if (!meta.group) return 'no-group';
  if (meta.groupSize < 2) return 'single-major';
  if (meta.groupDistinct > 1) return score > meta.groupMin ? 'major-above' : 'group-min-ambiguous';
  return 'group-equal';
}

function pairLabel(a, b) {
  if (a === 'major-above' && b === 'major-above') return 'major-line';
  if (a === 'below-line' || b === 'below-line') return 'anomaly';
  const aGroupish = a === 'group-equal' || a === 'group-line-missing' || a === 'single-major';
  const bGroupish = b === 'group-min-ambiguous' || b === 'group-equal' || b === 'single-major';
  if (aGroupish && bGroupish) return 'group-min';
  if (a === 'group-equal' || b === 'group-min-ambiguous') return 'group-min';
  return 'unclear';
}

// Group evidence for 2026: the institutions table holds one row per group with
// its minimum score; the majors table holds the rows. Major rows often leave
// batch_id / admission_type blank, so school + group id is the reliable link.
function load2026Meta() {
  const meta = new Map();
  const shards = new Map();
  for (const name of fs.readdirSync(DATA_DIR)) {
    if (!/^\d+\.json$/.test(name)) continue;
    const province = Number(name.replace('.json', ''));
    const shard = JSON.parse(fs.readFileSync(path.join(DATA_DIR, name), 'utf8'));
    shards.set(province, shard);
    const line = new Map();
    for (const inst of decodeRows(shard, 'institutions')) {
      const key = [inst.school_id, inst.special_group, inst.subject_category, inst.batch_name].join("|");
      const set = line.get(key) || new Set();
      if (Number.isFinite(inst.score_min)) set.add(inst.score_min);
      line.set(key, set);
    }
    const size = new Map();
    const majors = decodeRows(shard, 'majors');
    for (const row of majors) {
      const key = [row.school_id, row.special_group, row.subject_category, row.batch_name].join("|");
      size.set(key, (size.get(key) || 0) + 1);
    }
    for (const row of majors) {
      const key = [row.school_id, row.special_group, row.subject_category, row.batch_name].join("|");
      const lines = line.get(key);
      // Several institution rows can share one group id (different admission
      // types). With more than one distinct line the row cannot be attributed,
      // so it is reported as ambiguous instead of guessed.
      const distinct = lines ? [...lines] : [];
      meta.set(`${row.school_id}|${province}|${row.source_line}`, {
        group: String(row.special_group ?? ''),
        groupSize: size.get(key) || 1,
        groupLine: distinct.length === 1 ? distinct[0] : null,
        groupLineAmbiguous: distinct.length > 1,
        score: Number.isFinite(row.score_min) ? row.score_min : null,
        rank: Number.isFinite(row.rank_min) ? row.rank_min : null,
      });
    }
  }
  return { meta, shards };
}

// Raw 2025 metadata, read in the same order as load2025 so index i lines up.
async function load2025Meta(manifestFiles) {
  const metas = [];
  for (const file of manifestFiles) {
    if (fs.statSync(file.file).size === 0) continue;
    const rl = readline.createInterface({ input: fs.createReadStream(file.file), crlfDelay: Infinity });
    let n = 0;
    for await (const line of rl) {
      if (!line.trim()) continue;
      n += 1;
      const raw = JSON.parse(line);
      metas.push({
        group: String(raw.special_group ?? ''),
        province: Number(raw.admission_province_id),
        school: Number(raw.school_id),
        score: Number.isFinite(raw.score_min) ? raw.score_min : null,
        rank: Number.isFinite(raw.rank_min) ? raw.rank_min : null,
        fileLine: n,
        file: file.file,
      });
    }
  }
  return metas;
}

function group2025(metas, records) {
  if (metas.length !== records.length) throw new Error(`2025 meta/record length differ: ${metas.length} vs ${records.length}`);
  const stats = new Map();
  const keyAt = i => [records[i].school, records[i].province, records[i].batch, records[i].subject, metas[i].group].join('|');
  for (let i = 0; i < records.length; i += 1) {
    const key = keyAt(i);
    const g = stats.get(key) || { n: 0, distinct: new Set(), min: Infinity };
    g.n += 1;
    const score = records[i].score;
    if (score !== null) { g.distinct.add(score); if (score < g.min) g.min = score; }
    stats.set(key, g);
  }
  for (let i = 0; i < records.length; i += 1) {
    const r = records[i];
    const g = stats.get(keyAt(i));
    metas[i].groupSize = g ? g.n : 1;
    metas[i].groupDistinct = g ? g.distinct.size : 1;
    metas[i].groupMin = g ? g.min : r.score;
  }
  return metas;
}

async function main() {
  const started = Date.now();
  console.log('loading 2026 shards');
  const { meta: meta2026 } = load2026Meta();
  const { rows: y2026, index } = load2026(DATA_DIR);
  console.log(`2026 rows=${y2026.length}`);

  console.log('loading 2025 rows');
  const { records: y2025 } = await load2025(DEFAULT_RUN_ROOT);
  console.log(`2025 rows=${y2025.length}`);

  // Reload the manifest file list to read raw metadata in the same order.
  const manifestFiles = await (async () => {
    const paths = fs.readFileSync(path.join(DEFAULT_RUN_ROOT, 'accepted-2025-special.paths'), 'utf8').trim().split(/\r?\n/);
    return paths.map(rel => ({ file: path.join(BATCH_ROOT, rel.replace(/\//g, path.sep)) }));
  })();
  const meta2025 = await load2025Meta(manifestFiles);
  if (meta2025.length !== y2025.length) throw new Error(`2025 meta/record length differ: ${meta2025.length} vs ${y2025.length}`);
  group2025(meta2025, y2025);

  const tally2026 = {};
  for (const row of y2026) {
    const m = meta2026.get(`${row.school}|${row.province}|${row.line}`);
    const label = label2026({ groupSize: m?.groupSize ?? 1, groupLine: m?.groupLine ?? null, groupLineAmbiguous: m?.groupLineAmbiguous ?? false, score: row.score });
    tally2026[label] = (tally2026[label] || 0) + 1;
  }
  const tally2025 = {};
  for (let i = 0; i < y2025.length; i += 1) {
    const label = label2025(meta2025[i], y2025[i].score);
    tally2025[label] = (tally2025[label] || 0) + 1;
  }

  const indexExact = index2025(y2025);
  const matchAll = idx => {
    const matched = [];
    for (const row of y2026) {
      const result = classify(idx, row);
      if (result.status === 'matched') matched.push({ row, hit: result.hit });
    }
    return matched;
  };
  const exactPairs = matchAll(indexExact);
  // Mutate in place so hits stay the same record objects, then restore.
  const rawCampus = y2025.map(r => r.campus);
  y2025.forEach(r => { r.campus = r.campus ? normalizeCampus(r.campus) : ''; });
  const normIndex = index2025(y2025);
  const probe = y2026.map(row => ({ ...row, campus: row.campus ? normalizeCampus(row.campus) : '' }));
  const originals = new Map(y2026.map(row => [`${row.school}|${row.province}|${row.line}`, row]));
  const normPairs = [];
  for (const row of probe) {
    const result = classify(normIndex, row);
    if (result.status === 'matched') {
      normPairs.push({ row: originals.get(`${row.school}|${row.province}|${row.line}`), hit: result.hit });
    }
  }
  y2025.forEach((r, i) => { r.campus = rawCampus[i]; });

  const keyOfPair = p => `${p.row.school}|${p.row.province}|${p.row.line}`;
  const exactKeys = new Set(exactPairs.map(keyOfPair));
  const normKeys = new Set(normPairs.map(keyOfPair));
  const recovered = normPairs.filter(p => !exactKeys.has(keyOfPair(p)));
  const lost = exactPairs.filter(p => !normKeys.has(keyOfPair(p)));

  const variants = new Map();
  for (const row of y2026) if (row.campus) addTo(variants, normalizeCampus(row.campus), row.campus);
  const variantGroups = [...variants.entries()].filter(([, list]) => new Set(list).size > 1)
    .map(([key, list]) => ({ normalized: key, raw: [...new Set(list)] }));

  const cross = {};
  const anomalies = [];
  const recordMeta = new Map();
  for (let i = 0; i < y2025.length; i += 1) recordMeta.set(y2025[i], meta2025[i]);

  const campusLabels = new Map();
  for (const { row, hit } of normPairs) {
    const m2026 = meta2026.get(`${row.school}|${row.province}|${row.line}`);
    const m2025 = recordMeta.get(hit);
    const a = label2026({ groupSize: m2026?.groupSize ?? 1, groupLine: m2026?.groupLine ?? null, groupLineAmbiguous: m2026?.groupLineAmbiguous ?? false, score: row.score });
    const b = m2025 ? label2025(m2025, hit.score) : 'unknown';
    const label = pairLabel(a, b);
    campusLabels.set(row, label);
    cross[`${label}|${a}|${b}`] = (cross[`${label}|${a}|${b}`] || 0) + 1;
    if (a === 'below-line' && anomalies.length < 15) {
      anomalies.push({ school: row.school, province: row.province, major: row.name, score: row.score, groupLine: m2026.groupLine, line: row.line });
    }
  }
  const byLabel = {};
  for (const key of Object.keys(cross)) {
    const label = key.split('|')[0];
    byLabel[label] = (byLabel[label] || 0) + cross[key];
  }

  // Re-verify every normalised pair against the raw 2025 row it claims to use.
  const verify = { checked: 0, ok: 0, scoreMismatch: 0, rankMismatch: 0 };
  const examples = [];
  for (const { hit } of normPairs) {
    const m = recordMeta.get(hit);
    verify.checked += 1;
    if (m.score !== hit.score) verify.scoreMismatch += 1;
    else if (m.rank !== hit.rank) verify.rankMismatch += 1;
    else verify.ok += 1;
    if (examples.length < 3) examples.push({ school: m.school, fileLine: m.fileLine, score: m.score, rank: m.rank });
  }

  const out = {
    generatedAt: new Date().toISOString(),
    manifestSha256: MANIFEST_SHA256,
    y2026Rows: y2026.length,
    y2025Rows: y2025.length,
    labels2026: tally2026,
    labels2025: tally2025,
    pairsExact: exactPairs.length,
    pairsNormalized: normPairs.length,
    recoveredByCampus: recovered.length,
    lostByCampus: lost.length,
    recoveredExamples: recovered.slice(0, 10).map(p => ({
      school: p.row.school, province: p.row.province, major: p.row.name,
      campus2026: p.row.campus, campus2025: p.hit.campus,
      score2025: p.hit.score, score2026: p.row.score,
    })),
    lostExamples: lost.slice(0, 5).map(p => ({
      school: p.row.school, province: p.row.province, major: p.row.name,
      campus2026: p.row.campus, campus2025: p.hit.campus,
      score2025: p.hit.score, score2026: p.row.score,
    })),
    campusVariantGroups: variantGroups.slice(0, 40),
    campusVariantCount: variantGroups.length,
    pairLabelTotals: byLabel,
    pairLabelDetail: cross,
    belowGroupLine: anomalies,
    verify2025: verify,
    verify2026: verify.checked,
    elapsedMs: Date.now() - started,
  };
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.writeFileSync(path.join(OUT_DIR, 'labels.json'), JSON.stringify(out, null, 2));
  // The published trend only shows the normalised strict pairs; keep them in a
  // file the web build can shard by admission province.
  fs.writeFileSync(path.join(OUT_DIR, 'pairs-normalized.jsonl'), normPairs.map(({ row, hit }) => JSON.stringify({
    school_id: row.school, province: row.province, source_line: row.line,
    major_code: row.code, major_name: row.name, campus: row.campus,
    score_2025: hit.score, rank_2025: hit.rank, score_2026: row.score, rank_2026: row.rank,
    label: campusLabels.get(row),
  })).join('\n'));
  console.log(JSON.stringify({
    labels2026: out.labels2026, labels2025: out.labels2025,
    pairsExact: out.pairsExact, pairsNormalized: out.pairsNormalized,
    recovered: out.recoveredByCampus, lost: out.lostByCampus,
    variants: out.campusVariantCount, pairLabelTotals: out.pairLabelTotals,
    verify2025: out.verify2025, lostExamples: out.lostExamples,
  }, null, 2));
}

if (process.argv[1] && process.argv[1].endsWith('trend-labels.mjs')) {
  main().catch(error => { console.error(error); process.exit(1); });
}


