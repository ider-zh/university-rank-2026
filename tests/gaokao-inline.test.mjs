import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { scanSchools } from '../scripts/gaokao/schools.mjs';
import { labels, languages } from '../src/lib/gaokao-copy.ts';

test('all school codes in both releases are reachable independently of the ranked catalog', () => {
  const { directory, stats, universities, links } = scanSchools();
  assert.equal(Object.keys(directory).length, 2885);
  assert.equal(universities.length, 1000);
  assert.equal(links.length, 27);
  assert.deepEqual(stats[140][2026], { provinces: 24, institutions: 146, majors: 179 });
  assert.deepEqual(stats[31][2025], { provinces: 30, institutions: 157, majors: 628 });
  assert.deepEqual(Object.keys(stats[1221]), ['2025']);
  for (const [qid, code, site] of [
    ['Q15570', 1220, 'cuhk.edu.hk'],
    ['Q787360', 1221, 'cityu.edu.hk'],
  ]) {
    const { release } = JSON.parse(readFileSync('src/data/catalog.json'));
    const { profiles } = JSON.parse(readFileSync('public/data/' + release + '/universities/' + qid + '.json'));
    assert.equal(new URL(profiles.zh.website).hostname, site);
    assert.equal(links.find((l) => l.qid === qid).school_id, code);
  }
  for (const hint of JSON.parse(readFileSync('src/data/gaokao-campus-codes.json'))) {
    assert.notEqual(hint.school_id, hint.campus_id);
    assert.ok(hint.note.zh.replace(/[（）]/g, '').includes(directory[hint.campus_id].replace(/[（）]/g, '')));
  }
  for (const code of [37, 134, 1217, 1457, 3255, 3202, 3687]) {
    assert.ok(directory[code]);
    assert.equal(
      links.find((l) => l.school_id === code),
      undefined
    );
  }
});

test('all locales describe a single admission year without provenance or trend copy', () => {
  for (const lang of languages) {
    for (const text of Object.values(labels(lang))) {
      assert.ok(text.trim());
      assert.doesNotMatch(text, /gaokao\.cn|趋势|trend|出典|来源|待核|QID|school_id/i);
    }
  }
});
