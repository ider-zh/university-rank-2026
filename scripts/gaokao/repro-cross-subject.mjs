import fs from 'node:fs';
import path from 'node:path';

// Recheck every published candidate against the 2025 shard with subject-aware
// matching. The earlier req-diff used exact major names, so a 2026 physics row
// could be compared with a 2025 history row carrying the same base name.
const root = new URL('../../', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
const data = path.join(root, 'public/data');
const str = (s, v) => v === null || v === undefined ? '' : (s.strings[v] ?? '');
const base = n => n.split('（')[0].split('(')[0].trim();
const hasGroup = (s, r) => str(s, r[6]) === 'present' && str(s, r[5]) && str(s, r[5]) !== '0';
const typeOf = (s, r) => { const t = str(s, r[4]); return t && t !== '-' ? t : ''; };
const reqOf = (s, r) => str(s, r[9]) + '|' + str(s, r[10]);

function load(year, keyFn) {
  const index = JSON.parse(fs.readFileSync(path.join(data, `gaokao-${year}/index.json`), 'utf8'));
  const map = new Map();
  for (const p of index.provinces) for (const f of p.files) {
    const file = `public/data/gaokao-${year}/${f.file}`;
    const s = JSON.parse(fs.readFileSync(path.join(data, `gaokao-${year}`, f.file), 'utf8'));
    for (const r of s.majors) {
      const rec = { r, s, p: p.id, file, line: r[17], subject: str(s, r[1]), batch: str(s, r[2]), score: r[11], rank: r[13], name: str(s, r[18]), code: str(s, r[19]) };
      const k = keyFn(rec);
      if (!map.has(k)) map.set(k, []);
      map.get(k).push(rec);
    }
  }
  return map;
}
const B = load('2026', x => `${x.r[0]}|${x.p}|${x.line}`);
const A = load('2025', x => `${x.r[0]}|${x.p}|${x.code}|${base(x.name)}`);
const pairs = fs.readFileSync(path.join(root, 'reports/gaokao-trend-2025/pairs-normalized.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);
const out = { pairs: pairs.length, no2026: 0, no2025: 0, noSameSubject: 0, ambiguous: 0, scoreMismatch: 0, matched: 0, published: 0, publishedBad: 0 };
const examples = [];
for (const p of pairs) {
  const b = (B.get(`${p.school_id}|${p.province}|${p.source_line}`) || [])[0];
  if (!b) { out.no2026++; continue; }
  const cands = A.get(`${p.school_id}|${p.province}|${p.major_code}|${p.major_name}`) || [];
  if (!cands.length) { out.no2025++; continue; }
  const same = cands.filter(x => x.subject === b.subject);
  if (!same.length) {
    out.noSameSubject++;
    if (examples.length < 20) examples.push({ school: p.school_id, province: p.province, major: p.major_name, y2026: { line: b.line, subject: b.subject }, y2025: cands.map(x => ({ line: x.line, subject: x.subject, score: x.score })), reason: 'no-same-subject' });
    continue;
  }
  const exact = same.filter(x => x.batch === b.batch);
  const chosen = exact.length === 1 ? exact[0] : same.length === 1 ? same[0] : null;
  if (!chosen) { out.ambiguous++; continue; }
  if (chosen.score !== p.score_2025 || chosen.rank !== p.rank_2025) {
    out.scoreMismatch++;
    if (examples.length < 20) examples.push({ school: p.school_id, province: p.province, major: p.major_name, recorded: { score: p.score_2025, rank: p.rank_2025 }, chosen: { line: chosen.line, subject: chosen.subject, score: chosen.score, rank: chosen.rank }, reason: 'score-mismatch' });
    continue;
  }
  out.matched++;
  if (p.label === 'major-line' || p.label === 'group-min') out.published++;
}
console.log(out);
fs.writeFileSync(path.join(root, 'reports/gaokao-trend-2025/repro/cross-subject-audit.json'), JSON.stringify({ summary: out, examples }, null, 2));
