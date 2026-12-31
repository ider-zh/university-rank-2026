import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';

const json = (file) => JSON.parse(readFileSync(file, 'utf8'));
const defaultYears = [2025, 2026];

// Derive the directory from accepted rows, including schools with only major lines.
// A name match is useful for review, never sufficient to create a QID link.
export function scanSchools(read = json, years = defaultYears) {
  const directory = {};
  const stats = {};
  for (const year of years) {
    const path = 'public/data/gaokao-' + year + '/';
    const { schools } = read(path + 'school-provinces.json');
    const actual = {};
    for (const province of read(path + 'index.json').provinces) {
      const seen = new Set();
      for (const { file, schoolIds } of province.files) {
        assert.match(file, /^[0-9]{2}(?:-[a-z0-9]+)?\.json$/);
        const shard = read(path + file);
        assert.equal(shard.id, province.id);
        const ids = schoolIds && new Set(schoolIds);
        for (const kind of ['institutions', 'majors']) {
          for (const [code] of shard[kind]) {
            assert.ok(!ids || ids.has(String(code)));
            const title = shard.schools[code];
            assert.ok(title && Number.isInteger(code) && code > 0);
            directory[code] ??= title;
            assert.equal(directory[code], title);
            seen.add(code);
            stats[code] ??= {};
            stats[code][year] ??= { provinces: 0, institutions: 0, majors: 0 };
            stats[code][year][kind]++;
          }
        }
      }
      for (const code of seen) {
        (actual[code] ??= []).push(province.id);
        stats[code][year].provinces++;
      }
    }
    assert.deepEqual(actual, schools);
  }
  const { release } = read('src/data/catalog.json');
  const { universities } = read('public/data/' + release + '/ranking.json');
  const links = read('src/data/gaokao-links.json');
  assert.equal(new Set(links.map((l) => l.school_id)).size, links.length);
  assert.equal(new Set(links.map((l) => l.qid)).size, links.length);
  for (const { qid, school_id, title } of links) {
    const u = universities.find((u) => u.id === qid);
    assert.ok(u && ['CN', 'HK'].includes(u.countryCode), qid);
    assert.equal(u.names.zh, title);
    assert.equal(directory[school_id], title);
  }
  return { directory, stats, universities, links };
}
