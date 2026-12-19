import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { languages } from '../src/lib/gaokao-copy.ts';

const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url)));
const campus = read('../src/data/gaokao-campus-codes.json');
const links = read('../src/data/gaokao-links.json');

const CODE_WORDS = { zh: /代码/, en: /code/i, ja: /コード/ };

test('campus hints only cover verified school links and never the excluded codes', () => {
  const linked = new Set(links.map(l => l.school_id));
  const excluded = new Set([1217, 3429, 2379, 2380, 75, 3427, 2540, 2501, 1431, 1219, 3146, 1888, 3448, 2399, 1457, 3255, 3825, 1275, 1145, 2381, 3150, 3817]);
  assert.ok(campus.length > 0);
  for (const entry of campus) {
    assert.ok(linked.has(entry.school_id), `school ${entry.school_id} is not on the verified link list`);
    assert.ok(!excluded.has(entry.school_id), `campus unit ${entry.school_id} must not be linked`);
    for (const lang of languages) assert.ok(entry.note[lang]?.trim(), `missing ${lang} note for ${entry.school_id}`);
    assert.match(entry.basis, /章程/);
    assert.match(entry.source, /^https:\/\//);
  }
});

test('a hint may claim a separate code only when the cited clause quotes a code', () => {
  for (const entry of campus) {
    const citesCode = /代码/.test(entry.basis);
    for (const lang of languages) {
      const claims = CODE_WORDS[lang].test(entry.note[lang]);
      assert.equal(claims, citesCode, `${entry.school_id} ${lang}: code claim must follow the charter wording`);
    }
  }
});

test('campus wording follows each charter instead of a shared template', () => {
  const hit = campus.filter(c => c.school_id === 34);
  assert.equal(hit.length, 2);
  for (const c of hit) assert.match(c.note.zh, /招生代码不同|另有招生代码/);
  const sdu = campus.find(c => c.school_id === 126);
  assert.match(sdu.note.zh, /单独招生/);
  assert.match(sdu.note.zh, /分别填报、分别录取/);
  assert.doesNotMatch(sdu.note.zh, /代码/);
  const bnu = campus.find(c => c.school_id === 52);
  assert.match(bnu.note.zh, /珠海校区/);
  assert.match(bnu.note.zh, /分别填报、分别录取/);
  assert.doesNotMatch(bnu.note.zh, /代码/);
  const ruc = campus.find(c => c.school_id === 46);
  assert.match(ruc.note.zh, /单独学校代码/);
});

test('historical trend placeholder copy is gone until 2025 is verified', () => {
  const copy = readFileSync(new URL('../src/lib/gaokao-copy.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(copy, /trend:|pending:|campusCode:/);
  assert.doesNotMatch(copy, /历年趋势|历史年份待验收|Historical years/);
  const component = readFileSync(new URL('../src/components/Gaokao.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(component, /t\.trend|t\.pending/);
});
