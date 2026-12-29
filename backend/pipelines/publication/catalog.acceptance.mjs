import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { nearby } from '../../api/site-fields.mjs';

const read = path => JSON.parse(readFileSync(path));
const { release } = read('src/data/catalog.json');
const { release: sample } = read('src/data/release.json');

test('historical catalog retains admission boundaries and default scores', () => {
  const rows = read('public/data/' + release + '/ranking.json').universities;
  const ids = new Set(rows.map(row => row.id));
  assert.equal(rows.length, 1000);
  assert.equal(ids.size, rows.length);
  for (const id of ['Q859363', 'Q907311', 'Q17054681', 'Q422402', 'Q1206658']) assert(!ids.has(id));
  for (const row of rows) {
    const { reputation, academic, financial, faculty, alumnus } = row.metrics;
    const score = reputation * 25 + academic * 50 + financial * 10 + faculty * 5 + alumnus * 10;
    assert(Math.abs(row.sourceScore * 100 - score) < 1e-9);
    assert(Number.isInteger(row.siteRank));
  }
});

test('historical sample pairs each of six alumni feeds with its own sprite', () => {
  const dir = 'public/data/' + sample + '/';
  const { universityIds, files } = read(dir + 'manifest.json');
  assert.equal(universityIds.length, 6);
  let count = 0;
  for (const id of universityIds) {
    const value = read(dir + 'universities/' + id + '/alumni.json');
    assert.equal(value.release, sample);
    assert.equal(value.universityId, id);
    assert(value.sprite.url.startsWith('/media/' + sample + '/alumni/' + id + '.'));
    const bytes = readFileSync('public' + value.sprite.url);
    assert.equal(createHash('sha256').update(bytes).digest('hex'), files.find(f => f.path === value.sprite.url).sha256);
    count += value.people.length;
  }
  assert.equal(count, 96);
});

test('nine historical placements retain full image keys, wording and licenses', () => {
  const bytes = readFileSync('src/data/nearby-credits.json');
  assert.equal(createHash('sha256').update(bytes).digest('hex'),
    '9f6b485368f1ec399047657dd5584dc67b87063b93221affd5583dd6b0b6ea09');
  const entries = JSON.parse(bytes);
  assert.equal(new Set(entries.map(row => row.hash)).size, 9);
  assert.equal(entries.filter(row => row.cover).length, 3);
  for (const entry of entries) {
    assert.deepEqual(nearby(entry), entry);
    assert.throws(() => nearby({ ...entry, hash: entry.hash.slice(0, 16) }));
  }
});
