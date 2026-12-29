import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { cleanTitle } from '../contracts/campus.mjs';

test('strip File: namespace only at the start of titles', () => {
  for (const prefix of ['File:', 'FILE : ', 'file: ', ' fIlE :  ']) {
    assert.equal(cleanTitle(prefix + 'AMR I, JHU.jpg'), 'AMR I, JHU.jpg');
  }
  assert.equal(cleanTitle('Profile: campus.jpg'), 'Profile: campus.jpg');
});

test('30 schools, 48 normalized titles, 0 File: prefixes and the original 32 unreviewed entries', async () => {
  const rows = JSON.parse(await readFile('reports/campus-122-pilot.json'));
  const pilot = JSON.parse(await readFile('backend/pipelines/campus/collection/pilot.json'));
  const school = qid => rows.filter(row => row.qid === qid);
  assert.equal(Object.keys(pilot).length, 30);
  assert.deepEqual(new Set(rows.map(row => row.qid)), new Set(Object.keys(pilot)));
  assert.equal(rows.length, 48);
  assert.equal(rows.filter(row => !row.reviewed).length, 32);
  assert.equal(school('Q13371').filter(row => row.reviewed).length, 16);
  assert.deepEqual(rows.filter(row => /^\s*file\s*:/i.test(row.title)), []);
  const panorama = school('Q41506').find(r => r.id === 0);
  assert.deepEqual([panorama.width, panorama.height, panorama.flags.smallImage], [1280, 320, true]);
  const [lse] = school('Q174570');
  assert.deepEqual([lse.total, lse.flags.lowScore], [69, true]);
  assert.deepEqual(school('Q193727').map(r => r.title), ['AMR I, JHU.jpg']);
});
