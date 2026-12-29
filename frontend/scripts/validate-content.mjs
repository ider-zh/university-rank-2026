import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { validateSchoolProfile } from '../contracts/school-profile.mjs';

const read = path => JSON.parse(readFileSync(path, 'utf8'));
const { release } = read('src/data/catalog.json');
const ids = new Set(read('public/data/' + release + '/ranking.json').universities.map(u => u.id));
const content = 'public/content/' + release;
const manifest = read(content + '/manifest.json');
assert.equal(manifest.release, release);
assert.equal(new Set(manifest.ids).size, manifest.count);
assert.deepEqual(readdirSync(content).sort(), ['manifest.json', ...manifest.ids.map(id => id + '.json')].sort());
for (const id of manifest.ids) {
  assert(ids.has(id));
  const entry = read(content + '/' + id + '.json');
  assert.equal(entry.id, id);
  assert.equal(entry.release, release);
  const profile = read('public/data/' + release + '/universities/' + id + '.json');
  assert.equal(entry.sourceSnapshot, profile.sourceSnapshot);
  for (const locale of ['zh', 'en']) {
    const text = entry.introductions[locale].text;
    assert(typeof text === 'string' && text.trim() && !/<[^>]+>/.test(text), id);
  }
}
const directory = 'public/school-profiles/v1/' + release;
const profiles = readdirSync(directory);
for (const file of profiles) {
  const qid = file.slice(0, -5);
  assert(file.endsWith('.json') && ids.has(qid), file);
  assert(validateSchoolProfile(read(directory + '/' + file), { qid, release }).ok, file);
}
console.log('Verified', manifest.count, 'introductions and', profiles.length, 'profiles');
