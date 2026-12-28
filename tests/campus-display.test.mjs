import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { campusDisplay } from '../src/lib/campus-display.mjs';

test('campus display corrections follow only the three exact school and image pairs', () => {
  const { release } = JSON.parse(readFileSync('src/data/catalog.json'));
  const { universities } = JSON.parse(readFileSync('public/media/' + release + '/manifest.json'));
  const expected = { Q1136829: 'omit', Q1134606: 'clockwise', Q758659: 'clockwise' };
  const seen = [];
  for (const [id, {hero}] of Object.entries(universities)) {
    assert.equal(campusDisplay(id, hero?.sha256), expected[id] || 'normal');
    if (!(id in expected)) continue;
    seen.push(id);
    const hash = hero.sha256;
    assert.equal(campusDisplay(id, hash.slice(0, 16)), 'normal');
    assert.equal(campusDisplay(id, hash.slice(0, -1) + (hash.endsWith('0') ? '1' : '0')), 'normal');
    assert.equal(campusDisplay('Q1', hash), 'normal');
    assert.equal(campusDisplay(id, undefined), 'normal');
  }
  assert.deepEqual(seen.sort(), Object.keys(expected).sort());
});
