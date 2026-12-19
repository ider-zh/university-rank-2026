import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync } from 'node:fs';
import { readFile, readdir } from 'node:fs/promises';
import { join, relative, resolve, sep } from 'node:path';
import test from 'node:test';

const dist = resolve(process.env.UNIRANK_TEST_DIST || 'dist');
const catalogScope = process.env.UNIRANK_STATIC_SCOPE === 'catalog';
const skip = !process.env.UNIRANK_TEST_DIST && !catalogScope && !existsSync(dist)
  ? 'Run the production build first or set UNIRANK_TEST_DIST' : false;
const json = async file => JSON.parse(await readFile(file, 'utf8'));

test('production HTML covers every selected school in both languages', { skip }, async t => {
  const { release } = await json(catalogScope ? 'src/data/catalog.json' : 'src/data/release.json');
  const source = join(dist, 'data', release, catalogScope ? 'ranking.json' : 'ranking/core.json');
  const { universities } = await json(source);
  const ids = new Set(universities.map(u => u.id));
  assert.equal(ids.size, catalogScope ? 1000 : 6);
  const sample = await json('src/data/release.json');
  const featured = new Set((await json(join(dist, 'data', sample.release, 'ranking/core.json')))
    .universities.map(u => u.id));
  for (const locale of ['zh', 'en']) {
    const dir = join(dist, locale, 'university');
    const actual = (await readdir(dir, { withFileTypes: true })).filter(e => e.isDirectory()).map(e => e.name);
    assert.deepEqual(new Set(actual), ids, locale);
    for (const id of actual) {
      const html = await readFile(join(dir, id, 'index.html'), 'utf8');
      assert.match(html, /SchoolGallery\./, `${locale}/${id} gallery`);
      assert.match(html, /SchoolNews\./, `${locale}/${id} news`);
      // The shared inline script also contains the selector "[data-alumni]".
      assert.equal(/<details\b[^>]*\bdata-alumni\b/.test(html), featured.has(id), `${locale}/${id} alumni`);
    }
    assert.match(await readFile(join(dir, 'index.html'), 'utf8'), /UniversityDetail\./);
    t.diagnostic(`${locale}: ${actual.length} static school pages, 1 query page`);
  }
});

test('production output excludes all 32 unreviewed WebP hashes and QA badges', { skip }, async t => {
  const rows = await json('reports/campus-122-pilot.json');
  const pending = rows.filter(row => row.reviewed === false).map(row => row.sha256);
  assert.equal(pending.length, 32);
  assert.equal(new Set(pending).size, 32);
  for (const hash of pending) assert.match(hash, /^[a-f0-9]{64}$/);
  const badges = ['校属待核', '待授权', '待核实', 'Affiliation pending', 'Authorization pending',
    'Verification pending', '所属確認中', '承認待ち'];
  const hits = [];
  const badgeHits = [];
  let files = 0;
  let html = 0;
  const hashes = pending.map(hash => Buffer.from(hash));
  const labels = badges.map(label => Buffer.from(label));
  for (const entry of await readdir(dist, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const path = join(entry.parentPath, entry.name);
    const name = relative(dist, path).split(sep).join('/');
    const bytes = await readFile(path);
    files++;
    if (name.endsWith('.html')) html++;
    // Check the object itself even if it has been renamed or its URL was removed.
    const digest = createHash('sha256').update(bytes).digest('hex');
    for (const [i, hash] of pending.entries()) {
      if (digest === hash || name.includes(hash) || bytes.includes(hashes[i])) hits.push({ name, hash });
    }
    for (const [i, label] of badges.entries()) {
      if (bytes.includes(labels[i])) badgeHits.push({ name, label });
    }
  }
  t.diagnostic(`files=${files} html=${html} pendingHashes=${pending.length} hashHits=${hits.length} badgeHits=${badgeHits.length}`);
  assert.ok(html > 0, 'Empty build');
  assert.deepEqual(hits, []);
  assert.deepEqual(badgeHits, []);
  assert.equal(existsSync(join(dist, 'campus-qa.html')), false);
});
