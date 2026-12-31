import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { readFile, readdir } from 'node:fs/promises';
import { join, relative, resolve, sep } from 'node:path';
import test from 'node:test';
import { simplifyDisplay } from '../backend/pipelines/publication/simplify-zh.mjs';

const dist = resolve(process.env.UNIRANK_TEST_DIST || 'frontend/dist');
const skip = !process.env.UNIRANK_TEST_DIST && !existsSync(dist) ? 'Run the production build first' : false;
const json = async file => JSON.parse(await readFile(file, 'utf8'));

test('campus image CSP allows local and Harvard CDN images on both university routes', { skip }, async () => {
  const headers = (await readFile(join(dist, '_headers'), 'utf8')).split(/\r?\n/);
  for (const lang of ['zh', 'en', 'ja']) {
    const i = headers.indexOf('/' + lang + '/university/*');
    assert(i >= 0);
    assert.match(headers[i+1], /Content-Security-Policy: img-src 'self' data: https:\/\/cdn\.knogen\.com:10444 https:\/\/api\.unirank\.net https:\/\/wsrv\.nl\s*$/);
  }
});

test('repeat builds validate Chinese captions without rewriting Japanese or credits', () => {
  const photo = { url: '/media/test/campus/Q1/a.webp', caption: ['校園', 'Campus', '医療研究棟'],
    credits: [{ author: '學院' }] };
  const album = { schemaVersion: 1, release: 'test', id: 'Q1', photos: [photo] };
  assert.deepEqual(simplifyDisplay(album).photos[0], { ...photo, caption: ['校园', 'Campus', '医療研究棟'] });
});

test('all school URLs resolve to shared shells without per-school artifacts', { skip }, async () => {
  const redirects = await readFile(join(dist, '_redirects'), 'utf8');
  for (const locale of ['zh','en','ja']) {
    const dir = join(dist,locale,'university');
    assert.deepEqual(await readdir(dir), ['index.html']);
    assert.match(await readFile(join(dir,'index.html'),'utf8'), /UniversityDetail\./);
    assert.ok(redirects.includes('/'+locale+'/university/:id/  /'+locale+'/university/  200'));
  }
});

test('no data, photos, profiles or locks are shipped with the frontend', { skip }, async () => {
  for (const folder of ['media','news','data','overviews','content','school-profiles','us-data','assets.lock.json'])
    assert.equal(existsSync(join(dist,folder)),false,folder);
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
  const index = new Map();
  const candidates = new Set(existsSync('reports/campus-122-pilot.json') ? (await json('reports/campus-122-pilot.json')).map(r => r.sha256) : []);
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
  const denied = [...candidates];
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

test('reused Perth photograph displays the exact original account without the CSV escape', { skip: !existsSync(join(process.env.UNIRANK_DATA_ROOT || '.', 'src/data/catalog.json')) && 'Requires historical publication fixture' }, async () => {
  const root = process.env.UNIRANK_DATA_ROOT || '.';
  const { release } = await json(join(root,'src/data/catalog.json'));
  const media = join(root, 'public', 'media', release);
  const { hero } = await json(join(media, 'universities/Q1517021.json'));
  const album = await json(join(media, 'campus/Q1517021.json'));
  const photo = album.photos.find(p => p.hash === hero.sha256);
  assert.equal(hero.artist, '-wuppertaler');
  assert.equal(photo.credits[0].author, hero.artist);
  assert.equal(photo.credits[0].source, hero.sourcePage);
  assert.equal(photo.credits[0].licenseUrl, hero.licenseUrl);
  assert.equal(photo.rightsStatus, 'pending-rights');
});
