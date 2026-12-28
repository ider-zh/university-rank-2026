import test from 'node:test';
import assert from 'node:assert/strict';
import { overviewList } from '../src/lib/overview-list.mjs';

test('flattened lists keep the order, duplicates and punctuation used in the profile', () => {
  assert.deepEqual(overviewList('* 1933年 筹建. * 1944年 更名. * 1944年 更名.'), ['1933年 筹建.', '1944年 更名.', '1944年 更名.']);
  assert.deepEqual(overviewList('  * 文学部\n* 理学部'), ['文学部', '理学部']);
});

test('inline stars, emphasis, equations and incomplete markers stay plain text', () => {
  for (const input of ['* Example', 'Points * two * three', '* 200 * 50', '* One *   * Two',
    '**Bold** * Later', '* X **Y** * Z', 'School * Name', '']) {
    assert.equal(overviewList(input), undefined, input);
  }
});
