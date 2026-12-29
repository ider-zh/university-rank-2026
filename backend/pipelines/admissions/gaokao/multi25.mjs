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
const idx = new Map();
for (const r of m25.values()) {
  const k = `${r.school_id}|${r.province}|${norm(r.major_code)}|${norm(r.major_name).split('（')[0]}`;
  if (!idx.has(k)) idx.set(k, []);
  idx.get(k).push(r);
}
const pairs = fs.readFileSync(pairFile, 'utf8').trim().split(/\r?\n/).map(JSON.parse);
const by26 = new Map(pairs.map(p => [`${p.province}|${p.school_id}|${p.source_line}`, p]));
const reviewer = fs.readFileSync(`${reviewDir}/majors.jsonl`, 'utf8').trim().split(/\r?\n/).map(JSON.parse);

let multi = 0, uniqueByScore = 0, ambiguous = 0, chosenScoreMatch = 0;
const samples = [];
for (const r of reviewer) {
  const p = by26.get(`${r.province}|${r.school_id}|${r.m26.line}`);
  if (!p) continue;
  const a26 = m26.get(`${p.school_id}|${p.province}|${p.source_line}`);
  const all = idx.get(`${p.school_id}|${p.province}|${norm(p.major_code)}|${norm(p.major_name).split('（')[0]}`) || [];
  const same = all.filter(x => x.subject_category === a26.subject_category);
  if (same.length <= 1) continue;
  multi++;
  const scoreMatch = same.filter(x => Number(x.score_min) === Number(p.score_2025) && Number(x.rank_min) === Number(p.rank_2025));
  if (scoreMatch.length === 1) uniqueByScore++; else ambiguous++;
  if (Number(r.m25.min) === Number(p.score_2025)) chosenScoreMatch++;
  if (samples.length < 5) samples.push({ key: `${r.province}|${r.school_id}|${r.m26.line}`, school: r.school, name: r.m26.name, candidates: same.map(x => ({ line: x.source_line, score: x.score_min, rank: x.rank_min, name: x.major_name })), chosen: r.m25.line });
}
console.log(JSON.stringify({ multi, uniqueByScore, ambiguous, chosenScoreMatch, samples }, null, 2));
