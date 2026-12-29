import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { validateAlbum } from '../backend/pipelines/campus/release/interface.mjs';

test('the cross-school operations total cannot be used as a school album count', async () => {
  const file = 'docs/examples/campus-album-v1/Q13371.json';
  const album = JSON.parse(await readFile(file));
  const { operations } = JSON.parse(await readFile('reports/campus-album-122-evidence.json'));
  assert.throws(() => validateAlbum({ ...album, count: operations.total }, file), /E_COUNT/);
  assert.throws(() => validateAlbum({ ...album, count: operations }, file), /E_SCHEMA/);
});

test('2026-12-18 Harvard album versus operations photos: only bench IDs 7 and 16 differ', async () => {
  const { runs, photos } = JSON.parse(await readFile('reports/campus-harvard-20261218.json'));
  const album = JSON.parse(await readFile('docs/examples/campus-album-v1/Q13371.json'));
  // The historical run digest omits direct results. Its failed requests retain an error.
  const success = row => row.sha256 && !row.error && (row.result || row.route === 'direct');
  const inputs = new Set(['gallery', 'restored', 'verified', 'ratings']
    .flatMap(name => runs[name] ?? []).filter(success).map(row => row.sha256));
  const bench = new Set(runs.bench.filter(success).map(row => row.sha256));
  const delta = album.items.filter(item => !inputs.has(item.inputHash))
    .map(item => [item.id, item.sha256.slice(0, 12), bench.has(item.inputHash)]);
  const diagnostic = 'Unexpected difference by ID, WebP hash and bench membership: ' + JSON.stringify(delta);
  assert.deepEqual(delta, [[7, '45f4d158488e', true], [16, '4db7e1fcc204', true]], diagnostic);
  assert.equal(album.count, 16, diagnostic);
  assert.equal(inputs.size, 14, diagnostic);
  for (const item of album.items) {
    const reviewed = photos.find(p => p.id === item.id);
    assert.equal(reviewed.hash, item.sha256, 'WebP ID ' + item.id);
    assert.equal(reviewed.inputHash, item.inputHash, 'Input ID ' + item.id);
    assert.equal(reviewed.total, item.score.total, 'Score ID ' + item.id);
  }
});
