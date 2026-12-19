import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { labels, languages } from '../src/lib/gaokao-copy.ts';

const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url)));
const campus = read('../src/data/gaokao-campus-codes.json');
const links = read('../src/data/gaokao-links.json');

test('campus hints only cover verified school links and never the excluded codes', () => {
  const linked = new Set(links.map(l => l.school_id));
  const excluded = new Set([1217, 3429, 2379, 2380, 75, 3427, 2540, 2501, 1431, 1219, 3146, 1888, 3448, 2399, 1457, 3255, 3825, 1275, 1145, 2381, 3150, 3817]);
  assert.ok(campus.length > 0);
  for (const entry of campus) {
    assert.ok(linked.has(entry.school_id), `school ${entry.school_id} is not on the verified link list`);
    assert.ok(!excluded.has(entry.school_id), `campus unit ${entry.school_id} must not be linked`);
    for (const lang of languages) assert.ok(entry.campus[lang]?.trim(), `missing ${lang} campus name for ${entry.school_id}`);
    assert.match(entry.basis, /代码|分别填报|单独招生/, 'hint needs documented admission-code evidence');
    assert.match(entry.source, /^https:\/\//);
  }
});

test('campus hint copy names the campus and mentions a separate admission code in all three languages', () => {
  for (const lang of languages) {
    const text = labels(lang).campusCode;
    assert.match(text, /\{campus\}/);
    assert.ok(text.length > 12);
  }
  assert.match(labels('zh').campusCode, /另有招生代码/);
  assert.match(labels('en').campusCode, /separate admission code/);
  assert.match(labels('ja').campusCode, /別の入学コード/);
});

test('historical trend placeholder copy is gone until 2025 is verified', () => {
  const copy = readFileSync(new URL('../src/lib/gaokao-copy.ts', import.meta.url), 'utf8');
  assert.doesNotMatch(copy, /trend:|pending:/);
  assert.doesNotMatch(copy, /历年趋势|历史年份待验收|Historical years/);
  const component = readFileSync(new URL('../src/components/Gaokao.tsx', import.meta.url), 'utf8');
  assert.doesNotMatch(component, /t\.trend|t\.pending/);
});
