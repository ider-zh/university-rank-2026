import { dataPath } from './data-root.mjs';
import fs from 'node:fs';
import path from 'node:path';

const root = process.argv[2] || dataPath('public/data');
const years = ['2025', '2026'];
const literal = new Set(['school_id', 'score_min', 'rank_min', 'plan_count', 'major_spe_id', 'major_special_id', 'source_line', 'group_line']);
const norm = (v) => String(v ?? '').trim();
const hasKey = (v) => Boolean(norm(v)) && norm(v) !== '0';

function load(year) {
  const dir = path.join(root, `gaokao-${year}`);
  const index = JSON.parse(fs.readFileSync(path.join(dir, 'index.json'), 'utf8'));
  const majors = [];
  const institutions = [];
  for (const p of index.provinces) {
    for (const f of p.files) {
      const shard = JSON.parse(fs.readFileSync(path.join(dir, f.file), 'utf8'));
      const dec = (values, kind) => {
        const row = { province: p.id };
        index.columns[kind].forEach((key, i) => { row[key] = literal.has(key) ? values[i] : shard.strings[values[i]]; });
        return row;
      };
      for (const v of shard.majors || []) majors.push(dec(v, 'majors'));
      for (const v of shard.institutions || []) institutions.push(dec(v, 'institutions'));
    }
  }
  return { majors, institutions };
}

const out = {};
for (const year of years) {
  const { majors, institutions } = load(year);
  const line = new Map();
  const gkey = (g) => [g.province, g.school_id, g.batch_id, norm(g.subject_category), norm(g.group_name), norm(g.group_subject), norm(g.group_subject_codes), norm(g.group_first_subject_code), norm(g.admission_type)].join('|');
  const gcount = new Map();
  for (const g of institutions) {
    line.set(`${g.province}|${g.school_id}|${g.source_line}`, g);
    if (!hasKey(g.special_group)) continue;
    const k = gkey(g);
    gcount.set(k, (gcount.get(k) || 0) + 1);
  }
  let present = 0, keyed = 0, presentKeyed = 0, presentNoKey = 0, keyNotPresent = 0;
  let pointer = 0, pointerMissing = 0, pointerBadKey = 0, consistent = 0, nameDiff = 0, subjectDiff = 0, typeKnown = 0;
  let pointerUnique = 0, pointerUniqueType = 0;
  for (const m of majors) {
    const p = m.group_status === 'present';
    const k = hasKey(m.special_group);
    if (p) present++;
    if (k) keyed++;
    if (p && k) presentKeyed++;
    if (p && !k) presentNoKey++;
    if (!p && k) keyNotPresent++;
    if (!k) continue;
    const g = line.get(`${m.province}|${m.school_id}|${m.group_line}`);
    if (!g) { pointerMissing++; continue; }
    pointer++;
    if (!hasKey(g.special_group)) { pointerBadKey++; continue; }
    if ((gcount.get(gkey(g)) || 0) === 1) pointerUnique++;
    const gt = norm(g.admission_type);
    if ((gcount.get(gkey(g)) || 0) === 1 && gt && gt !== '-') pointerUniqueType++;
    if (norm(g.group_name) === norm(m.group_name)) consistent++; else nameDiff++;
    if (norm(g.group_subject) !== norm(m.group_subject)) subjectDiff++;
    if (norm(g.admission_type) && norm(g.admission_type) !== '-') typeKnown++;
  }
  out[year] = {
    rows: majors.length,
    groupLines: institutions.length,
    present, keyed, presentKeyed, presentNoKey, keyNotPresent,
    pointer, pointerMissing, pointerBadKey, nameDiff, subjectDiff, groupLineTypeKnown: typeKnown,
    pointerUnique, pointerUniqueType,
  };
}
console.log(JSON.stringify(out, null, 2));
