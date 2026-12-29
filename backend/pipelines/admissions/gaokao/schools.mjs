import { dataPath } from './data-root.mjs';
import { readFileSync, writeFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';

const read = (file) => JSON.parse(readFileSync(dataPath(file), 'utf8'));
const years = [2025, 2026];

// Derive the directory from accepted rows, including schools with only major lines.
// A name match is useful for review, never sufficient to create a QID link.
export function scanSchools() {
  const directory = {};
  const stats = {};
  for (const year of years) {
    const path = 'public/data/gaokao-' + year + '/';
    const { schools } = read(path + 'school-provinces.json');
    const actual = {};
    for (const province of read(path + 'index.json').provinces) {
      const seen = new Set();
      for (const { file, schoolIds } of province.files) {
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

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const { directory, stats, universities, links } = scanSchools();
  const rows = [
    [
      'school_id',
      'school',
      'qid',
      ...years.flatMap((y) => ['provinces', 'institutions', 'majors'].map((k) => y + '_' + k)),
      'route',
    ],
  ];
  for (const [code, title] of Object.entries(directory)) {
    const pair = links.find((l) => String(l.school_id) === code);
    rows.push([
      code,
      title,
      pair?.qid,
      ...years.flatMap((y) => Object.values(stats[code][y] || { provinces: '', institutions: '', majors: '' })),
      pair ? 'qid' : 'school',
    ]);
  }
  const names = new Set(Object.values(directory));
  const catalog = [['qid', 'region', 'school', 'school_id', 'status']];
  for (const u of universities) {
    const title = u.names.zh || u.names.en;
    const pair = links.find((l) => l.qid === u.id);
    const status = pair ? 'verified' : names.has(title) ? 'homonym-excluded' : 'no-verified-code';
    catalog.push([u.id, u.countryCode, title, pair?.school_id, status]);
  }
  writeFileSync(dataPath('reports/gaokao-inline-catalog.tsv'), catalog.map((row) => row.join('\t')).join('\n') + '\n');
  writeFileSync(dataPath('reports/gaokao-inline-coverage.tsv'), rows.map((row) => row.join('\t')).join('\n') + '\n');
  console.log({ catalog: universities.length, schools: rows.length - 1, verified: links.length });
  for (const u of universities.filter((u) => !links.some((l) => l.qid === u.id))) {
    const candidates = Object.keys(directory).filter((code) => directory[code] === u.names.zh);
    if (candidates.length || ['CN', 'HK', 'MO', 'TW'].includes(u.countryCode))
      console.log(u.id, u.countryCode, u.names.zh, candidates);
  }
}
