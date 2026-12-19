import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Web shards for the 2025 -> 2026 strict comparable trend. Only the pairs that
// passed trend-labels.mjs with a label the lead accepted are shipped:
//   major-line  both rows are major-level minimum scores -> "最低分" trend
//   group-min   both rows are explainable only as a group minimum -> "专业组最低分"
//   unclear / anomaly are dropped: no guessing, no interpolation.
const root = fileURLToPath(new URL('../../', import.meta.url));
const source = path.join(root, 'reports/gaokao-trend-2025/pairs-normalized.jsonl');
const outDir = path.join(root, 'public/data/gaokao-trend/2025-2026');
fs.mkdirSync(outDir, { recursive: true });
const keep = { 'major-line': 'm', 'group-min': 'g' };

const byProvince = new Map();
const dropped = {};
let total = 0;
let kept = 0;
for (const line of fs.readFileSync(source, 'utf8').split('\n')) {
  if (!line.trim()) continue;
  total += 1;
  const r = JSON.parse(line);
  const flag = keep[r.label];
  if (!flag) { dropped[r.label] = (dropped[r.label] || 0) + 1; continue; }
  kept += 1;
  if (!byProvince.has(r.province)) byProvince.set(r.province, []);
  byProvince.get(r.province).push([
    r.school_id, r.source_line, r.major_name, r.major_code, r.campus || '',
    r.score_2025, r.rank_2025 ?? null, r.score_2026, r.rank_2026 ?? null, flag,
  ]);
}

const summary = {};
for (const [province, pairs] of [...byProvince].sort((a, b) => a[0] - b[0])) {
  pairs.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const body = JSON.stringify({ from: 2025, to: 2026, province, pairs });
  fs.writeFileSync(path.join(outDir, province + '.json'), body);
  summary[province] = { pairs: pairs.length, bytes: Buffer.byteLength(body) };
}
const index = {
  from: 2025, to: 2026, total: kept, dropped, provinces: summary,
  note: 'Strict comparable majors only; group-min rows are labelled as group minimums. No interpolation, no inferred links.',
};
// Provinces with no accepted pair still get an empty shard so the page does not
// probe a missing file when a user opens their tables.
for (const province of JSON.parse(fs.readFileSync(path.join(root, 'public/data/gaokao-2026/index.json'))).provinces) {
  if (fs.existsSync(path.join(outDir, province.id + '.json'))) continue;
  fs.writeFileSync(path.join(outDir, province.id + '.json'), JSON.stringify({ from: 2025, to: 2026, province: province.id, pairs: [] }));
}
fs.writeFileSync(path.join(outDir, 'index.json'), JSON.stringify(index, null, 2) + '\n');
console.log(JSON.stringify({ total, kept, dropped, provinces: Object.keys(summary).length,
  major: Object.values(summary).reduce((n, s) => n, 0),
  bytes: Object.values(summary).reduce((n, s) => n + s.bytes, 0) }));
