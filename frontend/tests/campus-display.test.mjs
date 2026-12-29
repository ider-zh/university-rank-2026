import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { campusDisplay } from '../src/lib/campus-display.mjs';

test('campus display corrections follow only the three exact school and image pairs', () => {
  const { release } = JSON.parse(readFileSync('src/data/catalog.json'));
  const { universities } = JSON.parse(readFileSync('public/media/' + release + '/manifest.json'));
  const expected = {
    Q1136829: ['627514a2898abf8bca395ea88adb6674a5493b9ed1e633c0fb3112fa6e42dfe3', 'omit'],
    Q1134606: ['f1d41aeccaeb9487ef23db1dfeee4b0b983510f4a22b8dee19c414db31741780', 'clockwise'],
    Q758659: ['350b106d6168ea41ad8a78847b2b72facd7eeec8a933d94a66ae5f80a3db42c9', 'clockwise'],
  };
  for (const [id, {hero}] of Object.entries(universities)) {
    const pair = expected[id];
    assert.equal(campusDisplay(id, hero?.sha256), pair && pair[0] === hero?.sha256 ? pair[1] : 'normal');
  }
  for (const [id, [hash, correction]] of Object.entries(expected)) {
    assert(Object.hasOwn(universities, id));
    assert.equal(campusDisplay(id, hash), correction);
    assert.equal(campusDisplay(id, hash.slice(0, 16)), 'normal');
    assert.equal(campusDisplay(id, hash.slice(0, -1) + (hash.endsWith('0') ? '1' : '0')), 'normal');
    assert.equal(campusDisplay('Q1', hash), 'normal');
    assert.equal(campusDisplay(id, undefined), 'normal');
  }
});
