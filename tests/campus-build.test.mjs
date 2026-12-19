import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { readFile, readdir } from 'node:fs/promises';
import { join, relative, resolve, sep } from 'node:path';
import test from 'node:test';
import { readRelease } from '../scripts/campus/release.mjs';
import { validManifest } from '../src/lib/campus.mjs';
import { simplifyDisplay } from '../scripts/simplify-zh.mjs';

const dist = resolve(process.env.UNIRANK_TEST_DIST || 'dist');
const catalogScope = process.env.UNIRANK_STATIC_SCOPE === 'catalog';
const skip = !process.env.UNIRANK_TEST_DIST && !catalogScope && !existsSync(dist)
  ? 'Run the production build first or set UNIRANK_TEST_DIST' : false;
const json = async file => JSON.parse(await readFile(file, 'utf8'));

test('campus image CSP allows local and Harvard CDN images on both university routes', { skip }, async () => {
  const headers = (await readFile(join(dist, '_headers'), 'utf8')).split(/\r?\n/);
  for (const lang of ['zh', 'en']) {
    const i = headers.indexOf('/' + lang + '/university/*');
    assert(i >= 0);
    assert.match(headers[i+1], /Content-Security-Policy: img-src 'self' data: https:\/\/cdn\.knogen\.com:10444\s*$/);
  }
});

test('repeat builds validate Chinese captions without rewriting Japanese or credits', () => {
  const photo = { url: '/media/test/campus/Q1/a.webp', caption: ['校園', 'Campus', '医療研究棟'],
    credits: [{ author: '學院' }] };
  const album = { schemaVersion: 1, release: 'test', id: 'Q1', photos: [photo] };
  assert.deepEqual(simplifyDisplay(album).photos[0], { ...photo, caption: ['校园', 'Campus', '医療研究棟'] });
});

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

test('production ships exactly the authorized 30 schools and 48 images, in source order', { skip }, async t => {
  const index = await readRelease();
  const { release } = await json('src/data/catalog.json');
  const root = join(dist, 'media', release, 'campus');
  const files = new Set();
  assert.equal(index.size, 30);
  assert.equal([...index.values()].reduce((n, keys) => n + keys.size, 0), 48);
  const rows = await json('reports/campus-122-pilot.json');
  for (const [qid, keys] of index) {
    const album = await json(`archives/campus-release/${qid}.json`);
    const manifest = await json(join(root, qid + '.json'));
    assert(validManifest(manifest, qid, release), qid);
    assert.deepEqual(simplifyDisplay(manifest), manifest);
    assert.doesNotMatch(JSON.stringify(manifest), /preview|pendingReview|affiliationPending|reviewed|releaseBasis|releaseAuthorized|affiliationVerified|storageVerified|cdnVerified/);
    assert.deepEqual(manifest.photos.map(p => p.hash), album.items.map(i => i.sha256));
    assert.deepEqual(new Set(manifest.photos.map(p => p.hash)), keys);
    files.add(qid + '.json');
    for (const [i, photo] of manifest.photos.entries()) {
      const source = album.items[i];
      const row = rows.find(r => r.qid === qid && r.sha256 === photo.hash);
      assert.equal(source.reviewed, row.reviewed);
      for (const field of ['reviewer', 'reviewedAt', 'affiliationVerified']) assert(source[field] == null);
      assert.deepEqual([photo.low, photo.small, photo.total], [row.flags.lowScore, row.flags.smallImage, row.total]);
      assert.deepEqual(photo.caption, ['zh','en','ja'].map(lang => source.locale[lang]));
      const key = join(qid, photo.hash + '.webp');
      files.add(key);
      const bytes = await readFile(join(root, key));
      assert.equal(createHash('sha256').update(bytes).digest('hex'), photo.hash);
    }
  }
  const actual = (await readdir(root, { recursive: true, withFileTypes: true })).filter(e => e.isFile())
    .map(e => relative(root, join(e.parentPath, e.name)));
  assert.deepEqual(new Set(actual), files);
  t.diagnostic(`schools=${index.size} webp=${files.size - index.size}`);
});

function forbiddenHits(name, bytes, denied) {
  const digest = createHash('sha256').update(bytes).digest('hex');
  return denied.filter(hash => digest === hash || name.includes(hash) || bytes.includes(hash));
}

test('an omitted photo is detected in a URL, a path and renamed bytes', async () => {
  const [item] = (await json('archives/campus-release/release-manifest.json')).items;
  const bytes = await readFile(`archives/campus-release/${item.qid}/${item.sha256}.webp`);
  const omitted = [item.sha256];
  assert.deepEqual(forbiddenHits('index.html', Buffer.from('/' + item.sha256 + '.webp'), omitted), omitted);
  assert.deepEqual(forbiddenHits(item.sha256, Buffer.alloc(0), omitted), omitted);
  assert.deepEqual(forbiddenHits('renamed', bytes, omitted), omitted);
});

test('production output excludes unlisted WebP hashes and QA badges', { skip }, async t => {
  const index = await readRelease();
  const candidates = new Set((await json('reports/campus-122-pilot.json')).map(r => r.sha256));
  for (const directory of ['archives/campus-release', 'archives/campus-v1', 'archives/campus-preview']) {
    if (!existsSync(directory)) continue;
    for (const file of await readdir(directory, { recursive: true })) {
      const match = /([a-f0-9]{64})\.webp$/.exec(file);
      if (match) candidates.add(match[1]);
      if (/^Q\d+\.json$/.test(file)) {
        const album = await json(join(directory, file));
        for (const item of album.items ?? album.photos) candidates.add(item.sha256 ?? item.hash);
      }
    }
  }
  const allowed = new Set([...index.values()].flatMap(keys => [...keys]));
  const denied = [...candidates].filter(hash => !allowed.has(hash));
  const badges = ['校属待核', '待授权', '待核实', 'Affiliation pending', 'Authorization pending',
    'Verification pending', '所属確認中', '承認待ち', '確認中', '小图', 'Small image', '小画像'];
  const hits = [];
  const badgeHits = [];
  let files = 0;
  let html = 0;
  const labels = badges.map(label => Buffer.from(label));
  for (const entry of await readdir(dist, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const path = join(entry.parentPath, entry.name);
    const name = relative(dist, path).split(sep).join('/');
    const bytes = readFileSync(path);
    files++;
    if (name.endsWith('.html')) html++;
    for (const hash of forbiddenHits(name, bytes, denied)) hits.push({ name, hash });
    // Also reject unknown full hashes in campus URLs outside the candidate pool.
    if (bytes.includes('/campus/')) {
      for (const [, qid, hash] of bytes.toString().matchAll(/\/campus\/(Q\d+)\/([a-f0-9]{64})/g)) {
        if (!index.get(qid)?.has(hash)) hits.push({ name, hash });
      }
    }
    for (const [i, label] of badges.entries()) {
      if (!bytes.includes(labels[i])) continue;
      // A logo's Commons category is "Small images" (plural).
      if (label === 'Small image' && !/\bSmall image\b/.test(bytes.toString())) continue;
      badgeHits.push({ name, label });
    }
  }
  t.diagnostic(`files=${files} html=${html} unlistedHashes=${denied.length} hashHits=${hits.length} badgeHits=${badgeHits.length}`);
  assert.ok(html > 0, 'Empty build');
  assert.deepEqual(hits, []);
  assert.deepEqual(badgeHits, []);
  assert.equal(existsSync(join(dist, 'campus-qa.html')), false);
});
