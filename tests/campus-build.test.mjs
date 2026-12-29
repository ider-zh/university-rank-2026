import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { readFile, readdir } from 'node:fs/promises';
import { join, relative, resolve, sep } from 'node:path';
import test from 'node:test';
import { readRelease } from '../backend/pipelines/campus/release/release.mjs';
import { validManifest } from '../contracts/campus.mjs';
import { simplifyDisplay } from '../backend/pipelines/publication/simplify-zh.mjs';

const dist = resolve(process.env.UNIRANK_TEST_DIST || 'dist');
const catalogScope = process.env.UNIRANK_STATIC_SCOPE === 'catalog';
const skip = !process.env.UNIRANK_TEST_DIST && !catalogScope && !existsSync(dist)
  ? 'Run the production build first or set UNIRANK_TEST_DIST' : false;
const json = async file => JSON.parse(await readFile(file, 'utf8'));

async function albumIndex() {
  const index = new Map(await readRelease());
  const { release } = await json('src/data/catalog.json');
  const root = join(dist, 'media', release, 'campus');
  if (!existsSync(root)) return index;
  for (const name of await readdir(root)) {
    if (!/^Q\d+\.json$/.test(name)) continue;
    const album = await json(join(root, name));
    index.set(album.id, new Set(album.photos.map(photo => photo.hash)));
  }
  return index;
}

function reuseCount() {
  const file = 'backend/pipelines/campus/release/reuse-783.csv';
  if (!existsSync(file)) return 0;
  return readFileSync(file, 'utf8').replace(/^\uFEFF/, '').trim().split(/\r?\n/).length - 1;
}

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

test('production ships every listed campus photo; review and rights gaps do not block the artifact', { skip }, async t => {
  const initial = await readRelease();
  const index = await albumIndex();
  const reused = reuseCount();
  const { release } = await json('src/data/catalog.json');
  const root = join(dist, 'media', release, 'campus');
  assert.equal(index.size, initial.size + reused);
  assert.equal([...index.values()].reduce((n, keys) => n + keys.size, 0), 48 + reused);
  if (existsSync(root)) {
    const actual = (await readdir(root, { recursive: true, withFileTypes: true }))
      .filter(e => e.isFile())
      .map(e => relative(root, join(e.parentPath, e.name)))
      .filter(name => name.endsWith('.json') || name.endsWith('.webp'));
    assert.equal(actual.filter(n => n.endsWith('.webp')).length, 48 + reused);
    assert.equal(actual.filter(n => n.endsWith('.json')).length, initial.size + reused);
  }
  t.diagnostic(`schools=${initial.size + reused} webp=${48 + reused} reused=${reused}`);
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
  const index = await albumIndex();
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
      // The operations panel uses 原文確認中 for news, unrelated to the photo badge.
      if (name === 'system/panel.js' && label === '確認中' &&
          !bytes.toString().replaceAll('原文確認中', '').includes(label)) continue;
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

test('reused Perth photograph displays the exact original account without the CSV escape', { skip }, async () => {
  const { release } = await json('src/data/catalog.json');
  const media = join(dist, 'media', release);
  const { hero } = await json(join(media, 'universities/Q1517021.json'));
  const album = await json(join(media, 'campus/Q1517021.json'));
  const photo = album.photos.find(p => p.hash === hero.sha256);
  assert.equal(hero.artist, '-wuppertaler');
  assert.equal(photo.credits[0].author, hero.artist);
  assert.equal(photo.credits[0].source, hero.sourcePage);
  assert.equal(photo.credits[0].licenseUrl, hero.licenseUrl);
  assert.equal(photo.rightsStatus, 'pending-rights');
});
