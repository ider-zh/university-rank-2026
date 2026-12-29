import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';

const root = dataPath('public/data');
const reviewDir = dataPath('private/gaokao-review');
const pairFile = dataPath('reports/gaokao-trend-2025/pairs-normalized.jsonl');
const literal = new Set(['school_id', 'score_min', 'rank_min', 'plan_count', 'major_spe_id', 'major_special_id', 'source_line', 'group_line']);
const norm = (v) => String(v ?? '').trim();
const hasKey = (v) => Boolean(norm(v)) && norm(v) !== '0';

function load(year) {
  const dir = path.join(root, `gaokao-${year}`);
  const index = JSON.parse(fs.readFileSync(path.join(dir, 'index.json'), 'utf8'));
  const byKey = new Map();
  for (const p of index.provinces) {
    for (const f of p.files) {
      const shard = JSON.parse(fs.readFileSync(path.join(dir, f.file), 'utf8'));
      const dec = (values) => {
        const row = { province: p.id };
        index.columns.majors.forEach((key, i) => { row[key] = literal.has(key) ? values[i] : shard.strings[values[i]]; });
        return row;
      };
      for (const v of shard.majors || []) {
        const r = dec(v);
        byKey.set(`${r.school_id}|${r.province}|${r.source_line}`, r);
      }
    }
  }
  return byKey;
}

const m25 = load('2025');
const m26 = load('2026');
const m25Index = new Map();
for (const r of m25.values()) {
  const k = `${r.school_id}|${r.province}|${norm(r.major_code)}|${norm(r.major_name).split('（')[0]}`;
  if (!m25Index.has(k)) m25Index.set(k, []);
  m25Index.get(k).push(r);
}

const reviewer = fs.readFileSync(path.join(reviewDir, 'majors.jsonl'), 'utf8').trim().split(/\r?\n/).map(JSON.parse);
let subjMismatch = 0, batchMismatch = 0, nameMismatch = 0, bothPresent = 0;
const revSet = new Set();
for (const r of reviewer) {
  if (r.m25.subject !== r.m26.subject) subjMismatch++;
  if (r.m25.batch !== r.m26.batch) batchMismatch++;
  if (r.m25.name !== r.m26.name) nameMismatch++;
  if (hasKey(r.m25.group) && hasKey(r.m26.group)) bothPresent++;
  revSet.add(`${r.province}|${r.school_id}|${r.m26.line}`);
}

const pairs = fs.readFileSync(pairFile, 'utf8').trim().split(/\r?\n/).map(JSON.parse);
const ourSet = new Set();
let ourCount = 0, noRow25 = 0, multi25 = 0, noGroup25 = 0, noGroup26 = 0;
for (const p of pairs) {
  const a26 = m26.get(`${p.school_id}|${p.province}|${p.source_line}`);
  if (!a26) continue;
  if (!hasKey(a26.special_group)) { noGroup26++; continue; }
  const cands = (m25Index.get(`${p.school_id}|${p.province}|${norm(p.major_code)}|${norm(p.major_name).split('（')[0]}`) || [])
    .filter(x => x.subject_category === a26.subject_category);
  if (!cands.length) { noRow25++; continue; }
  if (cands.length !== 1) { multi25++; continue; }
  const a25 = cands[0];
  if (!hasKey(a25.special_group)) { noGroup25++; continue; }
  ourCount++;
  ourSet.add(`${p.province}|${p.school_id}|${p.source_line}`);
}

const revOnly = [...revSet].filter(k => !ourSet.has(k));
const ourOnly = [...ourSet].filter(k => !revSet.has(k));
console.log(JSON.stringify({
  reviewer: reviewer.length, subjMismatch, batchMismatch, nameMismatch, bothPresent,
  ourCount, noRow25, multi25, noGroup25, noGroup26,
  revOnly: revOnly.length, ourOnly: ourOnly.length,
  revOnlySample: revOnly.slice(0, 8), ourOnlySample: ourOnly.slice(0, 8),
}, null, 2));

let uniq = 0, scoreSame = 0, rankSame = 0, noSubjCandidate = 0, crossOnly = 0;
for (const p of pairs) {
  const a26 = m26.get(`${p.school_id}|${p.province}|${p.source_line}`);
  if (!a26) continue;
  const key = `${p.school_id}|${p.province}|${norm(p.major_code)}|${norm(p.major_name).split('（')[0]}`;
  const all = m25Index.get(key) || [];
  const same = all.filter(x => x.subject_category === a26.subject_category);
  if (same.length === 1) {
    uniq++;
    if (Number(same[0].score_min) === Number(p.score_2025)) scoreSame++;
    if (Number(same[0].rank_min) === Number(p.rank_2025)) rankSame++;
  } else if (!same.length) {
    noSubjCandidate++;
    if (all.length) crossOnly++;
  }
}
console.log(JSON.stringify({ pairs: pairs.length, uniqueSameSubject: uniq, scoreSame, rankSame, noSubjCandidate, crossOnly }, null, 2));
