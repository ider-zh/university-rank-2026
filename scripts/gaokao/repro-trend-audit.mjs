import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';

// Reproduces the 2025-2026 trend audit from the shipped, whitelisted shards.
// Usage: node --max-old-space-size=6144 scripts/gaokao/repro-trend-audit.mjs
const root = new URL('../../', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const data = path.join(root, 'public/data');
const outDir = path.join(root, 'reports/gaokao-trend-2025/repro');
fs.mkdirSync(outDir, { recursive: true });

const sha = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
const str = (s, v) => v === null || v === undefined ? '' : (s.strings[v] ?? '');
const hasGroup = (s, r) => str(s, r[6]) === 'present' && str(s, r[5]) && str(s, r[5]) !== '0';
const typeOf = (s, r) => { const t = str(s, r[4]); return t && t !== '-' ? t : ''; };
const reqOf = (s, r) => str(s, r[9]) + '|' + str(s, r[10]);

function load(year) {
  const indexPath = path.join(data, `gaokao-${year}/index.json`);
  const index = JSON.parse(fs.readFileSync(indexPath, 'utf8'));
  const majors = new Map(), lines = new Map();
  for (const p of index.provinces) for (const f of p.files) {
    const file = path.join(data, `gaokao-${year}`, f.file);
    const s = JSON.parse(fs.readFileSync(file, 'utf8'));
    for (const r of s.majors) {
      const rec = { r, s, p: p.id, file: `public/data/gaokao-${year}/${f.file}`, line: r[17] };
      if (year === '2026') majors.set(`${r[0]}|${p.id}|${r[17]}`, rec);
      else {
        const k = `${r[0]}|${p.id}|${str(s, r[19])}|${str(s, r[18]).split('（')[0]}`;
        if (!majors.has(k)) majors.set(k, []);
        majors.get(k).push(rec);
      }
      if (!hasGroup(s, r)) continue;
      const k5 = [r[0], p.id, str(s, r[2]), str(s, r[1]), str(s, r[5])].join('|');
      lines.set('S' + k5, (lines.get('S' + k5) || 0) + 1);
    }
    for (const r of s.institutions) {
      if (!hasGroup(s, r)) continue;
      const k5 = [r[0], p.id, str(s, r[2]), str(s, r[1]), str(s, r[5])].join('|');
      if (!lines.has(k5)) lines.set(k5, []);
      lines.get(k5).push({ r, s, file: `public/data/gaokao-${year}/${f.file}`, line: r[17] });
    }
  }
  return { majors, lines, indexSha: sha(indexPath), index };
}

const A = load('2025'), B = load('2026');
const pairsPath = path.join(root, 'reports/gaokao-trend-2025/pairs-normalized.jsonl');
const pairs = fs.readFileSync(pairsPath, 'utf8').trim().split('\n').map(line => JSON.parse(line));
const summary = { pairs: pairs.length, pairsSha256: sha(pairsPath), y2025IndexSha256: A.indexSha, y2026IndexSha256: B.indexSha, bothGrouped: 0, groupLineUnique: 0, typeEqual: 0, typeDiff: 0, nameDiff: 0, reqDiff: 0, majorTypeKnown: 0, majorTypeMissing: 0, labelMajorLine: 0, labelGroupMin: 0, labelUnclear: 0, labelAnomaly: 0 };
const selected = [], excluded = [];
for (const p of pairs) {
  const b = B.majors.get(`${p.school_id}|${p.province}|${p.source_line}`);
  if (!b) continue;
  const aList = (A.majors.get(`${p.school_id}|${p.province}|${p.major_code}|${p.major_name}`) || [])
    .filter(x => str(x.s, x.r[1]) === str(b.s, b.r[1]));
  if (aList.length !== 1) continue;
  const a = aList[0];
  if (typeOf(a.s, a.r) && typeOf(b.s, b.r)) summary.majorTypeKnown++;
  else summary.majorTypeMissing++;
  if (!hasGroup(a.s, a.r) || !hasGroup(b.s, b.r)) continue;
  summary.bothGrouped++;
  const ka = [a.r[0], p.province, str(a.s, a.r[2]), str(a.s, a.r[1]), str(a.s, a.r[5])].join('|');
  const kb = [b.r[0], p.province, str(b.s, b.r[2]), str(b.s, b.r[1]), str(b.s, b.r[5])].join('|');
  const la = A.lines.get(ka) || [], lb = B.lines.get(kb) || [];
  if (la.length !== 1 || lb.length !== 1) continue;
  summary.groupLineUnique++;
  const ra = la[0], rb = lb[0];
  const ta = typeOf(ra.s, ra.r), tb = typeOf(rb.s, rb.r);
  if (!ta || !tb) continue;
  const base = {
    school: p.school_id, province: p.province, major_code: p.major_code, major_name: p.major_name,
    label: p.label,
    y2025: { path: a.file, line: a.line, group: str(a.s, a.r[5]), group_name: str(a.s, a.r[7]) },
    y2026: { path: b.file, line: b.line, group: str(b.s, b.r[5]), group_name: str(b.s, b.r[7]) },
    group2025: { path: ra.file, line: ra.line, requirement: reqOf(ra.s, ra.r), type: ta, score: ra.r[11] },
    group2026: { path: rb.file, line: rb.line, requirement: reqOf(rb.s, rb.r), type: tb, score: rb.r[11] },
    campus2025: null, campus2026: null, status: 'candidate', publishable: false,
  };
  if (reqOf(ra.s, ra.r) !== reqOf(rb.s, rb.r)) { summary.reqDiff++; excluded.push({ ...base, reason: 'requirement-mismatch' }); continue; }
  if (str(ra.s, ra.r[7]) !== str(rb.s, rb.r[7])) { summary.nameDiff++; continue; }
  if (ta !== tb) { summary.typeDiff++; continue; }
  summary.typeEqual++;
  summary['label_' + p.label] = (summary['label_' + p.label] || 0) + 1;
  if (p.label === 'major-line') {
    summary.labelMajorLine++;
    selected.push({ ...base, status: 'retracted-type-backfilled-from-group-line', publishable: false });
  }
}
// Per-side grouped counts and the widest interpretation (either side grouped).
let g25 = 0, g26 = 0, either = 0;
for (const p of pairs) {
  const aList = A.majors.get(`${p.school_id}|${p.province}|${p.major_code}|${p.major_name}`);
  const b = B.majors.get(`${p.school_id}|${p.province}|${p.source_line}`);
  if (!aList || aList.length !== 1 || !b) continue;
  const x = hasGroup(aList[0].s, aList[0].r), y = hasGroup(b.s, b.r);
  if (x) g25++;
  if (y) g26++;
  if (x || y) either++;
}
Object.assign(summary, { g2025: g25, g2026: g26, eitherSide: either });
fs.writeFileSync(path.join(outDir, 'summary.json'), JSON.stringify(summary, null, 2));
fs.writeFileSync(path.join(outDir, 'retracted-5581-with-lines.jsonl'), selected.map(x => JSON.stringify(x)).join('\n') + '\n');
fs.writeFileSync(path.join(outDir, 'excluded-requirement-17.json'), JSON.stringify(excluded, null, 2));
console.log(summary);
