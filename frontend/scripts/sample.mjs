import assert from 'node:assert/strict';
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { dev } from 'astro';
import { DEFAULT_WEIGHTS, normalizeWeights, rankUniversities } from '../src/lib/ranking.mjs';

assert(!process.env.CF_PAGES, 'Local sample only');
mkdirSync('.cache', { recursive: true });
const dir = mkdtempSync('.cache/demo-');
process.once('exit', () => rmSync(dir, { recursive: true, force: true }));
process.env.UNIRANK_SAMPLE_DIR = dir;
const pointer = name => JSON.parse(readFileSync('src/data/' + name + '.json')).release;
const catalog = pointer('catalog');
const sample = pointer('release');
const write = (release, file, data) => {
  const path = join(dir, 'data', release, file);
  mkdirSync(join(path, '..'), { recursive: true });
  writeFileSync(path, JSON.stringify({ release, ...data }));
};
const weights = normalizeWeights(DEFAULT_WEIGHTS);
const schools = [
  ['示例大学甲', 'Example University A', 'サンプル大学A', 'JP', 'Asia'],
  ['示例大学乙', 'Example University B', 'サンプル大学B', 'GB', 'Europe'],
].map(([zh, en, ja, countryCode, continent], i) => {
  const metrics = i === 0
    ? { reputation: 0.81, academic: 0.79, financial: 0.8, faculty: 0.8, alumnus: 0.8 }
    : { reputation: 0.8, academic: 0.78, financial: 0.8, faculty: 0.8, alumnus: 0.79 };
  const sourceScore = Object.entries(weights).reduce((sum, [key, weight]) => sum + metrics[key] * weight, 0);
  return { id: 'Q99000000' + (i + 1), names: { zh, en, ja }, countryCode, continent, logo: null,
    sourceRank: i + 1, sourceScore, metrics };
});
write(catalog, 'ranking.json', { universities: schools });
write(catalog, 'manifest.json', { universityCount: schools.length, excludedCount: 0, subjects: [] });
write(sample, 'ranking/core.json', { universities: schools });
write(sample, 'manifest.json', { scoring: { weights } });
for (const university of schools) {
  const profiles = {};
  for (const [locale, name] of Object.entries(university.names)) {
    const profile = { id: university.id, name, locale, description: '', descriptionLanguage: locale,
      website: null, wikiUrl: null, coordinates: null, infobox: [], externalRankings: [] };
    profiles[locale] = profile;
    write(sample, 'universities/' + university.id + '/profile.' + locale + '.json', profile);
  }
  write(catalog, 'universities/' + university.id + '.json', { university, profiles });
}
for (const file of ['favicon.svg', 'unirank.svg', 'system']) cpSync(join('public', file), join(dir, file), { recursive: true });
const check = process.argv.includes('--check');
const server = await dev({ publicDir: dir, server: { host: '127.0.0.1', port: 0 } });
if (check) {
  try {
    const base = 'http://127.0.0.1:' + server.address.port;
    assert.deepEqual(await (await fetch(base + '/data/admissions-schools.json')).json(), {});
    const ranking = await (await fetch(base + '/data/' + catalog + '/ranking.json')).json();
    assert.deepEqual(ranking.universities, schools);
    assert.equal((await fetch(base + '/api/v1/operations')).status, 404);
    const expected = rankUniversities(schools, DEFAULT_WEIGHTS);
    for (const lang of ['zh', 'en', 'ja']) {
      const home = await fetch(base + '/' + lang + '/');
      assert.equal(home.status, 200);
      const html = await home.text();
      for (const { id, score, metrics } of expected) {
        assert(Object.values(metrics).every(value => value >= 0 && value <= 1));
        const display = score.toFixed(2);
        assert(html.includes('>' + display + '</span>'), lang + ' ranking ' + display);
        const detail = await fetch(base + '/' + lang + '/university/' + id + '/');
        assert.equal(detail.status, 200);
        assert((await detail.text()).includes(display + ' / 100'), lang + ' ' + id + ' ' + display);
        console.log(lang, id, display);
      }
    }
    console.log('Verified nine local sample pages');
  } finally {
    await server.stop();
  }
}
