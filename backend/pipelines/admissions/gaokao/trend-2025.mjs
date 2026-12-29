// Offline 2025 -> 2026 major (专业) trend matcher.
//
// Only the accepted 2025 special partitions are read. The 2025 side is a raw
// JSONL partition set; the 2026 side is the published dictionary-encoded shard
// set the site renders, so every pair can later be anchored by
// (school_id, province, source_line).
//
// Two facts shape the keys:
// - The provider's 专业代码 is a per-year display code (电气工程及其自动化 37 -> 36),
//   so the code is compared but never used as the join key.
// - The same major carries different annotations between years: 2025 often
//   repeats notes such as （含…）（办学地点：翔安校区）inside 专业名称 while 2026
//   keeps a cleaner name. Names are therefore compared on the base name, with
//   every trailing parenthesis peeled off, and the campus extracted from those
//   notes. Two 2025 variants of one base name stay ambiguous and are never
//   collapsed into one row.
//
// A 2026 major is comparable only when base name, campus, batch and subject all
// match exactly one 2025 record, the major code also matches, and the admission
// type matches or is blank on both sides. Name-matched pairs whose code changed,
// pairs with a one-sided admission type, ambiguous pairs and misses are counted
// and reported, never guessed. No year is interpolated.

import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { decodeRows } from '../../../../contracts/gaokao.mjs';

export const MANIFEST_SHA256 = '37c2bc7fc898ee81268ad2ac241c2ac48e5734c506b612ca637222c5b895876e';
export const DEFAULT_RUN_ROOT = process.env.GAOKAO_ROOT || dataPath('private/gaokao');
export const EXPECTED = { files: 3056, rows: 777901, provinces: 31, emptyFiles: 212 };

const clean = value => String(value ?? '').trim();
const dash = value => {
  const text = clean(value);
  return text === '-' || text === '—' || text === '--' ? '' : text;
};
const campusName = value => clean(value).replace(/^[（(]+|[）)]+$/g, '').trim();

const tailGroup = /[（(]([^（）()]*)[）)]\s*$/;
const location = /办学地点\s*[：:]\s*([^）)；;，,]{1,24}?(?:校区|分校))/;
const campusToken = /([^\s：:，,；;、（）()]{1,12}(?:校区|分校))/g;

function campusFromText(text) {
  const value = clean(text);
  if (!value) return '';
  const located = value.match(location);
  if (located) return campusName(located[1]);
  const all = [...value.matchAll(campusToken)].map(m => m[1]);
  return all.length ? campusName(all.at(-1)) : '';
}

export function parseName(raw) {
  let name = clean(raw);
  const notes = [];
  let match = name.match(tailGroup);
  while (match) {
    notes.unshift(match[1]);
    name = name.slice(0, match.index).trim();
    match = name.match(tailGroup);
  }
  const note = notes.join('；');
  const single = notes.length === 1 && /^[^，,；;：:]{1,12}(校区|分校)$/.test(notes[0]);
  return { name: name || clean(raw), note, campus: campusFromText(note) || campusFromText(clean(raw)) || (single ? campusName(notes[0]) : '') };
}

export function normalize2025(row) {
  const parsed = parseName(row.major_name);
  const textCampus = campusFromText(row.campus_text);
  return {
    school: Number(row.school_id),
    province: Number(row.admission_province_id),
    batch: dash(row.batch_name),
    subject: dash(row.subject_category),
    type: dash(row.admission_type),
    campus: textCampus || parsed.campus,
    code: clean(row.major_code),
    name: parsed.name,
    note: parsed.note || clean(row.campus_text),
    score: Number.isFinite(row.score_min) ? row.score_min : null,
    rank: Number.isFinite(row.rank_min) ? row.rank_min : null,
    line: row.source_line ?? row.raw?.id ?? null,
  };
}

export function normalize2026(row, province) {
  const parsed = parseName(row.major_name);
  return {
    school: Number(row.school_id),
    province: Number(province),
    batch: dash(row.batch_name),
    subject: dash(row.subject_category),
    type: dash(row.admission_type),
    campus: parsed.campus,
    code: clean(row.major_code),
    name: parsed.name,
    note: parsed.note,
    score: Number.isFinite(row.score_min) ? row.score_min : null,
    rank: Number.isFinite(row.rank_min) ? row.rank_min : null,
    line: row.source_line ?? null,
  };
}

export const keyOf = (r, dims) => dims.map(d => String(r[d] ?? '')).join('\u0001');
export const NAME_KEY = ['school', 'province', 'campus', 'batch', 'subject', 'name'];

function push(map, key, value) {
  const list = map.get(key);
  if (list) list.push(value);
  else map.set(key, [value]);
}

export function index2025(records) {
  const byName = new Map();
  const byLoose = new Map();
  const schools = new Set();
  for (const r of records) {
    schools.add(r.school);
    if (!r.name) continue;
    push(byName, keyOf(r, NAME_KEY), r);
    push(byLoose, keyOf(r, ['school', 'province', 'name']), r);
  }
  return { byName, byLoose, schools };
}

function uniqueScore(list) {
  const seen = new Map();
  for (const r of list) {
    const signature = `${r.score}|${r.rank}`;
    if (!seen.has(signature)) seen.set(signature, r);
  }
  return [...seen.values()];
}

const DIMENSIONS = ['campus', 'batch', 'subject'];

// Explain a miss by comparing the 2026 row with the 2025 rows of the same
// school, province and base name. Returns the first differing dimension so the
// report can say why a major did not pair instead of "no record".
export function explainMiss(index, r) {
  const candidates = index.byLoose.get(keyOf(r, ['school', 'province', 'name'])) || [];
  if (!candidates.length) return 'no-2025-record';
  const changed = DIMENSIONS.filter(dim => candidates.every(c => c[dim] !== r[dim]));
  if (changed.length) return `${changed[0]}-mismatch`;
  return 'ambiguous-multiple-scores';
}

export function classify(index, r) {
  if (!r.code) return { status: 'excluded', reason: 'missing-major-code' };
  if (!r.name) return { status: 'excluded', reason: 'missing-major-name' };
  if (!index.schools.has(r.school)) return { status: 'excluded', reason: 'no-2025-school' };
  const candidates = index.byName.get(keyOf(r, NAME_KEY)) || [];
  if (!candidates.length) return { status: 'excluded', reason: explainMiss(index, r) };
  const distinct = uniqueScore(candidates);
  if (distinct.length > 1) return { status: 'excluded', reason: 'ambiguous-multiple-scores', candidates: distinct.length };
  const hit = distinct[0];
  // Both admissions types present and different: the two rows describe
  // different programmes, so the scores are not a trend. Checked before the
  // code tier so a changed code cannot mask a type conflict.
  if (!!hit.type !== !!r.type) return { status: 'tier2', reason: 'type-one-sided', hit };
  if (hit.type !== r.type) return { status: 'excluded', reason: 'type-mismatch' };
  if (hit.code !== r.code) return { status: 'tier2', reason: 'major-code-changed', hit };
  return { status: 'matched', hit };
}

export async function verifyManifest(runRoot) {
  const shaFile = path.join(runRoot, 'accepted-2025-special.sha256');
  const pathsFile = path.join(runRoot, 'accepted-2025-special.paths');
  const digest = crypto.createHash('sha256').update(fs.readFileSync(shaFile)).digest('hex');
  const paths = fs.readFileSync(pathsFile, 'utf8').trim().split(/\r?\n/);
  const lines = fs.readFileSync(shaFile, 'utf8').trim().split(/\r?\n/);
  if (paths.length !== lines.length) throw new Error(`path/sha count differ: ${paths.length} vs ${lines.length}`);
  const batchRoot = path.join(runRoot, 'full', 'batches', 'gaokao-cn-20261219');
  const files = paths.map((rel, i) => ({ rel, file: path.join(batchRoot, rel.replace(/\//g, path.sep)), expected: lines[i].trim().split(/\s+/)[0] }));
  return { digest, digestOk: digest === MANIFEST_SHA256, files };
}

async function readRows(files, onRow) {
  let rows = 0;
  let emptyFiles = 0;
  const provinces = new Set();
  const mismatched = [];
  for (const f of files) {
    const stat = fs.statSync(f.file);
    if (stat.size === 0) { emptyFiles += 1; continue; }
    const hash = crypto.createHash('sha256');
    for await (const chunk of fs.createReadStream(f.file)) hash.update(chunk);
    if (hash.digest('hex') !== f.expected) mismatched.push(f.rel);
    const rl = readline.createInterface({ input: fs.createReadStream(f.file), crlfDelay: Infinity });
    for await (const line of rl) {
      if (!line.trim()) continue;
      const row = JSON.parse(line);
      rows += 1;
      provinces.add(Number(row.admission_province_id));
      onRow(row);
    }
  }
  return { rows, provinces: provinces.size, emptyFiles, mismatched };
}

export async function load2025(runRoot = DEFAULT_RUN_ROOT) {
  const manifest = await verifyManifest(runRoot);
  const records = [];
  const stats = await readRows(manifest.files, row => records.push(normalize2025(row)));
  return { records, stats: { ...stats, files: manifest.files.length, digest: manifest.digest, digestOk: manifest.digestOk } };
}

export function load2026(dataDir) {
  const index = JSON.parse(fs.readFileSync(path.join(dataDir, 'index.json'), 'utf8'));
  const rows = [];
  const names = new Map();
  for (const province of index.provinces) {
    for (const file of province.files) {
      const shard = JSON.parse(fs.readFileSync(path.join(dataDir, file.file), 'utf8'));
      for (const [id, name] of Object.entries(shard.schools)) names.set(Number(id), name);
      for (const major of decodeRows(shard, 'majors')) rows.push({ ...normalize2026(major, province.id), provinceName: province.name });
    }
  }
  return { rows, index, names };
}

export function buildTrend({ y2025, y2026 }) {
  const index = index2025(y2025);
  const reasons = {};
  const perProvince = new Map();
  const examples = { matched: [], tier2: [], excluded: {} };
  const strict = [];
  const tier2 = [];
  const excluded = [];
  for (const r of y2026) {
    const province = perProvince.get(r.province) || { id: r.province, name: r.provinceName, majors: 0, matched: 0, tier2: 0, excluded: 0 };
    province.majors += 1;
    const result = classify(index, r);
    if (result.status === 'matched') {
      province.matched += 1;
      strict.push({ school_id: r.school, province: r.province, source_line: r.line, major_code: r.code, major_name: r.name, campus: r.campus, score_2025: result.hit.score, rank_2025: result.hit.rank, score_2026: r.score, rank_2026: r.rank });
      if (examples.matched.length < 8) examples.matched.push({ school: r.school, province: r.provinceName, major: r.name, code: r.code, campus: r.campus, score_2025: result.hit.score, rank_2025: result.hit.rank, score_2026: r.score, rank_2026: r.rank });
    } else if (result.status === 'tier2') {
      province.tier2 += 1;
      tier2.push({ school_id: r.school, province: r.province, source_line: r.line, major_name: r.name, campus: r.campus, reason: result.reason, code_2025: result.hit.code, code_2026: r.code, score_2025: result.hit.score, score_2026: r.score });
      if (examples.tier2.length < 8) examples.tier2.push({ school: r.school, province: r.provinceName, major: r.name, reason: result.reason, code_2025: result.hit.code, code_2026: r.code, score_2025: result.hit.score, score_2026: r.score });
    } else {
      province.excluded += 1;
      reasons[result.reason] = (reasons[result.reason] || 0) + 1;
      // Keep the 2025 side of the near miss so the report can show which
      // dimension actually moved (batch names change across reform years).
      const near = index.byLoose.get(keyOf(r, ['school', 'province', 'name'])) || [];
      excluded.push({
        school_id: r.school, province: r.province, source_line: r.line, major_name: r.name, campus: r.campus, reason: result.reason,
        batch_2026: r.batch, subject_2026: r.subject, type_2026: r.type,
        batch_2025: near[0]?.batch ?? null, subject_2025: near[0]?.subject ?? null, campus_2025: near[0]?.campus ?? null, type_2025: near[0]?.type ?? null,
      });
      if (!examples.excluded[result.reason]) examples.excluded[result.reason] = { school: r.school, province: r.provinceName, major: r.name, code: r.code, batch: r.batch, subject: r.subject, type: r.type, campus: r.campus };
    }
    perProvince.set(r.province, province);
  }
  return { strict, tier2, excluded, reasons, perProvince: [...perProvince.values()].sort((a, b) => a.id - b.id), examples };
}

async function main() {
  const runRoot = process.argv[2] || DEFAULT_RUN_ROOT;
  const dataDir = process.argv[3] || dataPath('public/data/gaokao-2026');
  const outDir = process.argv[4] || dataPath('reports/gaokao-trend-2025');
  const started = Date.now();
  const y2025 = await load2025(runRoot);
  const s = y2025.stats;
  console.log(`2025: files=${s.files} rows=${s.rows} provinces=${s.provinces} empty=${s.emptyFiles} digest=${s.digestOk ? 'ok' : 'MISMATCH'} shaMismatch=${s.mismatched.length}`);
  for (const [key, value] of Object.entries(EXPECTED)) if (s[key] !== value) console.log(`WARN expected ${key}=${value} got ${s[key]}`);
  const { rows: r2026, names } = load2026(dataDir);
  console.log(`2026: majors=${r2026.length}`);
  const trend = buildTrend({ y2025: y2025.records, y2026: r2026 });
  const summary = {
    generatedAt: new Date().toISOString(),
    source: {
      manifestSha256: s.digest,
      manifestOk: s.digestOk,
      files: s.files,
      filesSha256Checked: s.files - s.emptyFiles,
      shaMismatches: s.mismatched,
      rows: s.rows,
      provinces: s.provinces,
      emptyFiles: s.emptyFiles,
      expected: EXPECTED,
    },
    y2026: { majors: r2026.length, provinces: new Set(r2026.map(r => r.province)).size },
    result: {
      comparable: trend.strict.length,
      comparableRate: Number((trend.strict.length / r2026.length * 100).toFixed(2)),
      notComparable: trend.tier2.length,
      tier2Reasons: trend.tier2.reduce((acc, p) => ({ ...acc, [p.reason]: (acc[p.reason] || 0) + 1 }), {}),
      excluded: Object.values(trend.reasons).reduce((a, b) => a + b, 0),
      reasons: trend.reasons,
    },
    perProvince: trend.perProvince.map(p => ({ ...p, rate: Number((p.matched / p.majors * 100).toFixed(2)) })),
    examples: trend.examples,
    elapsedMs: Date.now() - started,
  };
  fs.mkdirSync(outDir, { recursive: true });
  fs.writeFileSync(path.join(outDir, 'summary.json'), JSON.stringify(summary, null, 2));
  fs.writeFileSync(path.join(outDir, 'pairs.jsonl'), trend.strict.map(p => JSON.stringify({ ...p, school: names.get(p.school_id) || '' })).join('\n'));
  fs.writeFileSync(path.join(outDir, 'not-comparable.jsonl'), trend.tier2.map(p => JSON.stringify({ ...p, school: names.get(p.school_id) || '' })).join('\n'));
  fs.writeFileSync(path.join(outDir, 'excluded.jsonl'), trend.excluded.map(p => JSON.stringify({ ...p, school: names.get(p.school_id) || '' })).join('\n'));
  console.log(JSON.stringify(summary.result, null, 2));
  console.log(`wrote ${outDir} in ${summary.elapsedMs}ms, pairs=${trend.strict.length}, tier2=${trend.tier2.length}`);
}

if (process.argv[1] && process.argv[1].endsWith('trend-2025.mjs')) {
  main().catch(error => { console.error(error); process.exit(1); });
}
