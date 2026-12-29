import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { join, dirname } from 'node:path';
import { tmpdir } from 'node:os';
import { linkSync, mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { gateway } from '../backend/api/path-gateway.mjs';
import { createApiServer } from '../backend/api/server.mjs';
import { createCatalog } from '../backend/api/site-catalog.mjs';
import { columns } from '../contracts/gaokao.mjs';
import { validateRuntimeProfile } from '../contracts/school-profile.mjs';
import { listen } from './api-listen.mjs';

const release = 'catalog-20260101T000000Z';
const sample = 'sample-20260101T000000Z';
const id = 'Q990000001';
const catalog = 'public/data/' + release;
const school = 'universities/' + id;
const detail = catalog + '/' + school + '.json';
const marker = 'internal-only';
const origin = 'https://www.unirank.net';
const digest = data => createHash('sha256').update(data).digest('hex');
const webp = Buffer.from('UklGRiIAAABXRUJQVlA4IBYAAAAwAQCdASoBAAEADsD+JaQAA3AAAAAA', 'base64');
const hash = digest(webp);
const photo = '/media/' + release + '/campus/' + id + '/' + hash + '.webp';
const logo = '/media/' + release + '/logos/' + id + '.' + hash.slice(0, 16) + '.webp';
const sprite = '/media/' + sample + '/alumni/' + id + '.webp';
const news = '/news/test.png';
const names = { zh: '示例学校', en: 'Example', ja: 'サンプル' };
const localized = fn => Object.fromEntries(Object.entries(names).map(([key, name]) => [key, fn(name, key)]));

function fixture(score = 0.8) {
  const university = {
    id, names: { ...names, notes: marker }, countryCode: 'JP', continent: 'Asia', siteRank: 1,
    sourceRank: 2, sourceScore: score, eligibility: marker,
    metrics: { academic: score, reputation: score, financial: score, faculty: score, alumnus: score, log: marker },
  };
  const asset = { url: logo, sha256: hash, width: 1, height: 1, artist: 'Example', permissionEvidence: marker };
  const profile = localized((name, lang) => ({
    name, description: name + score, descriptionLanguage: lang, website: null, wikiUrl: 'https://example.org/' + lang,
    infobox: [{ key: 'city', label: 'City', value: 'Example', evidence: marker }], externalRankings: [],
  }));
  const files = {
    'src/data/catalog.json': { release }, 'src/data/release.json': { release: sample },
    'src/data/site.json': { coverId: id, display: { [id]: { [hash]: 'clockwise' } },
      news: [{ path: news, license: 'Public domain', source: 'https://commons.wikimedia.org/wiki/File:Example.png', credit: 'Example' }] },
    'src/data/nearby-credits.json': [{ id, hash, author: names, source: 'https://example.org', hidden: marker }],
    'src/data/gaokao-links.json': [{ school_id: 7, title: names.zh, qid: id, extra: marker }],
    'src/data/gaokao-campus-codes.json': [{ school_id: 7, campus_id: 8, note: names, basis: marker }],
    'public/data/admissions-schools.json': { 7: names.zh },
    [catalog + '/manifest.json']: { release, universityCount: 1, excludedCount: 0,
      subjects: [{ id: 'subject-1', name: 'Art', count: 1, hidden: marker }] },
    [catalog + '/ranking.json']: { release, universities: [university] },
    [catalog + '/subjects/subject-1.json']: { release, source: 'legacy-2025', rows: [{ id, rank: 1, score, log: marker }] },
    [detail]: { release, university, profiles: profile, snapshot: marker },
    ['public/media/' + release + '/manifest.json']: { release, universities: { [id]: { logo: asset, hero: null } } },
    ['public/media/' + release + '/campus/' + id + '.json']: {
      release, id, schemaVersion: 1, photos: [{ hash, width: 1, height: 1, url: photo, total: null, parts: null,
        small: true, low: false, caption: ['校园', 'Campus', 'キャンパス'], rightsStatus: 'licensed',
        credits: [{ title: 'Campus', author: 'Example', license: 'CC0', source: 'https://example.org', private: marker }] }],
    },
    ['public' + photo]: webp, ['public' + logo]: webp, ['public' + sprite]: webp,
    ['public' + news]: Buffer.from('89504e470d0a1a0a', 'hex'),
    'public/news/other.png': webp, 'public/media/private.json': { key: marker },
    ['public/data/' + sample + '/ranking/core.json']: { release: sample, universities: [{ id, logo: null }] },
    ['public/data/' + sample + '/' + school + '/alumni.json']: {
      release: sample, universityId: id, sprite: { url: sprite, width: 1, height: 1 }, sampling: marker,
      people: [{ id: 'Q990000009', names, rect: { x: 0, y: 0, width: 1, height: 1 }, relationshipVerified: false, relationshipSource: marker }],
    },
    ['public/school-profiles/v1/' + release + '/' + id + '.json']: {
      release, qid: id, schemaVersion: 'school-profile-v1', evidence: marker,
      locales: localized(name => ({ descriptionMd: name, infobox: [], approval: marker })),
    },
    ['public/content/' + release + '/' + id + '.json']: { id, release, introductions: localized(text => ({ text, sources: [marker] })) },
    ['public/overviews/' + release + '/' + id + '.json']: { id, release, paragraphs: { zh: [names.zh], en: [names.en] }, polish: marker },
    ['public/us-data/' + release + '/' + id + '.json']: {
      id, release, institutions: [{ name: 'Example', unitid: marker,
        outcomes: { median6: { value: 40000, unit: 'USD', reportingYear: '2024', field: marker } },
        safety: [{ campusId: '1', campusName: 'Main', year: 2025, geography: 'campus', category: 'Fires',
          metrics: [{ key: 'Total Fires', value: 0, extra: marker }], sourceFile: marker }] }],
    },
  };
  for (const year of [2025, 2026]) {
    const dir = 'public/data/gaokao-' + year + '/';
    files[dir + 'index.json'] = { year, provinces: [{ id: 1, name: 'Example', files: [{ file: '1-a.json', schoolIds: ['7'] }] }], hashes: marker };
    files[dir + 'school-provinces.json'] = { year, schools: { 7: [1] } };
    files[dir + '1-a.json'] = { id: 1, schools: { 7: names.zh }, strings: ['Example'],
      institutions: [columns.institutions.map((_, i) => i ? 0 : 7)], majors: [], notes: marker };
  }
  return files;
}

function write(path, data) {
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, data);
}

function activate(root, version) {
  write(join(root, 'next.json'), JSON.stringify({ version }));
  renameSync(join(root, 'next.json'), join(root, 'current.json'));
}

function publish(root, files = fixture(), changes = {}) {
  const entries = Object.entries(files).map(([name, value]) =>
    [name, Buffer.isBuffer(value) ? value : Buffer.from(JSON.stringify(value))]);
  const manifest = Buffer.from(JSON.stringify({
    schema: 1, scope: 'isolated', catalog: release, sample, withdrawalWatermark: 0, withdrawn: [],
    files: entries.map(([name, bytes]) => ({ name, sha256: digest(bytes), size: bytes.length })), ...changes,
  }));
  const version = digest(manifest);
  const dir = join(root, 'releases', version);
  for (const [name, bytes] of entries) write(join(dir, name), bytes);
  write(join(dir, 'manifest.json'), manifest);
  activate(root, version);
  return version;
}

async function setup(t, isolated = true) {
  const root = mkdtempSync(join(tmpdir(), 'site-api-'));
  const version = publish(root);
  const api = createApiServer({ siteRoot: root, isolated, profile: { root, release }, origins: 'https://preview.example' });
  const proxy = gateway({ profile: await listen(api) });
  const host = await listen(proxy);
  t.after(() => {
    api.close();
    proxy.close();
    rmSync(root, { recursive: true, force: true });
  });
  const site = host + '/api/v1/site';
  const base = site + '/' + version + '/';
  async function get(route) {
    const response = await fetch(route ? base + route : site);
    assert.equal(response.status, 200, route);
    const value = await response.text();
    assert(!value.includes(marker), route);
    return JSON.parse(value);
  }
  return { root, version, host, site, base, get };
}

test('site gateway projects rankings, detail, all school sections, admissions and credits', async t => {
  const { get, base, host } = await setup(t);
  const meta = await get();
  assert.deepEqual(meta.years, [2026, 2025]);
  assert.deepEqual(meta.alumniIds, []);
  assert.equal(meta.display[id][hash], 'clockwise');
  const ranking = await get('rankings');
  assert.deepEqual(ranking.universities[0].names, names);
  assert.equal(host + ranking.logos[id], base + logo.slice(1));
  assert.equal(host + meta.subjects[0].url, base + 'subjects/subject-1');
  assert.deepEqual((await get('subjects/subject-1')).rows, [{ id, rank: 1, score: 0.8 }]);
  assert.deepEqual((await get(school)).university, ranking.universities[0]);
  const profile = await get(school + '/profile');
  assert(validateRuntimeProfile(profile, { release, qid: id }).ok);
  for (const lang of Object.keys(names)) {
    const partial = await get(school + '/profile?locale=' + lang);
    assert.deepEqual(partial.locales, { [lang]: profile.locales[lang] });
  }
  assert.equal((await get(school + '/content')).introductions.ja.text, names.ja);
  assert.equal((await get(school + '/overview')).paragraphs.ja, undefined);
  const institution = (await get(school + '/us')).institutions[0];
  assert.deepEqual(institution.outcomes.median6, { value: 40000, unit: 'USD', reportingYear: '2024' });
  assert.equal(institution.safety[0].metrics[0].value, 0);
  assert.equal((await fetch(base + school + '/alumni')).status, 404);
  assert.equal((await get(school + '/media')).logo.artist, 'Example');
  assert.equal(host + (await get(school + '/campus')).photos[0].url, base + photo.slice(1));
  const credits = await get('credits');
  assert.deepEqual(credits.alumni, []);
  assert.deepEqual(credits.campusIds, [id]);
  assert.equal(credits.news[0].credit, 'Example');
  assert.equal(credits.articles[id].en, 'https://example.org/en');
  assert.equal((await get('admissions/schools'))[7], names.zh);
  assert.equal((await get('admissions/links'))[0].qid, id);
  assert.deepEqual((await get('admissions/campus-codes'))[0].note, names);
  for (const year of meta.years) {
    const prefix = 'gaokao/' + year + '/';
    assert.equal((await get(prefix + 'index.json')).year, year);
    assert.deepEqual((await get(prefix + 'school-provinces.json')).schools[7], [1]);
    assert.equal((await get(prefix + '1-a.json')).institutions[0][0], 7);
  }
});

test('exact origins, preflight, HEAD, conditional GET, query and resource boundaries', async t => {
  const { base, site } = await setup(t);
  const headers = { origin };
  const first = await fetch(site, { headers });
  assert.equal(first.headers.get('access-control-allow-origin'), origin);
  assert.match(first.headers.get('vary'), /Origin/);
  assert.match(first.headers.get('cache-control'), /must-revalidate/);
  const etag = first.headers.get('etag');
  const cached = await fetch(site, { headers: { origin, 'if-none-match': '"old", W/' + etag } });
  assert.equal(cached.status, 304);
  assert.equal(cached.headers.get('access-control-allow-origin'), origin);
  assert.equal(await cached.text(), '');
  const head = await fetch(site, { method: 'HEAD' });
  assert.equal(head.headers.get('etag'), etag);
  assert.equal(await head.text(), '');
  const preflight = await fetch(site, { method: 'OPTIONS', headers: { origin: 'https://preview.example' } });
  assert.equal(preflight.status, 204);
  assert.match(preflight.headers.get('access-control-allow-headers'), /If-None-Match/);
  assert.equal((await fetch(site, { headers: { origin: origin + '.example' } })).headers.get('access-control-allow-origin'), null);
  assert.equal((await fetch(site, { method: 'POST' })).status, 405);
  for (const url of [site + '?v=1', base + 'rankings?limit=3', base + school + '/profile?locale=fr',
    base + school + '/profile?locale=en&locale=zh']) assert.equal((await fetch(url)).status, 400);
  for (const path of ['public/media/private.json', 'media/private.json', 'news/other.png', 'subjects/other',
    'gaokao/2026/1-b.json', 'universities/Q0', 'universities/Q9', 'media/%2e%2e%2fprivate.json']) {
    assert.equal((await fetch(base + path)).status, 404, path);
  }
  assert.equal((await fetch(base + sprite.slice(1))).status, 404);
  for (const url of [photo, logo, news]) {
    const response = await fetch(base + url.slice(1));
    assert.equal(response.status, 200);
    assert.match(response.headers.get('cache-control'), /no-store/);
    assert.equal(response.headers.get('content-type'), url === news ? 'image/png' : 'image/webp');
  }
});

test('immutable scope, pointer, member digest and link failures close access and recover', async t => {
  const { root, site, base, version } = await setup(t);
  const dir = join(root, 'releases', version);
  assert.equal((await fetch(site)).status, 200);
  write(join(dir, 'manifest.json'), '{}');
  assert.equal((await fetch(site)).status, 503);
  assert.equal(publish(root), version);
  const target = join(dir, detail);
  write(target, '{}');
  assert.equal((await fetch(base + school)).status, 503);
  write(target, JSON.stringify(fixture()[detail]));
  assert.equal((await fetch(base + school)).status, 200);
  linkSync(target, join(root, 'link.json'));
  assert.equal((await fetch(base + school)).status, 503);
  activate(root, '1'.repeat(64));
  assert.equal((await fetch(site)).status, 503);
  activate(root, version);
  assert.equal((await fetch(site)).status, 200);
  publish(root, fixture(), { scope: 'public' });
  assert.equal((await fetch(site)).status, 503);
  write(join(root, 'current.json'), '{"version":".."}');
  assert.equal((await fetch(site)).status, 503);
});

test('ordinary deployment rejects isolated snapshots and incomplete public approvals', async t => {
  const { root, site } = await setup(t, false);
  assert.equal((await fetch(site)).status, 503);
  publish(root, fixture(), { scope: 'public', review: 'pending' });
  assert.equal((await fetch(site)).status, 503);
});

test('concurrent reads never mix versions and withdrawals override stale tags and rollback', async t => {
  const { root, site, base, version } = await setup(t);
  const tag = (await fetch(base + logo.slice(1))).headers.get('etag');
  const headers = { origin, 'if-none-match': tag };
  const changed = publish(root, fixture(0.9));
  const next = site + '/' + changed + '/';
  const reads = Array.from({ length: 24 }, async (_, i) => {
    const old = i % 2 === 0;
    const response = await fetch((old ? base : next) + school);
    assert([200, 409].includes(response.status));
    if (response.ok) assert.equal((await response.json()).university.sourceScore, old ? 0.8 : 0.9);
  });
  activate(root, version);
  await Promise.all(reads);
  activate(root, changed);
  assert.equal((await (await fetch(next + 'rankings')).json()).universities[0].sourceScore, 0.9);
  const stale = await fetch(base + logo.slice(1), { headers });
  assert.equal(stale.status, 409);
  assert.match(stale.headers.get('cache-control'), /no-store/);
  assert.equal(stale.headers.get('access-control-allow-origin'), origin);
  publish(root, fixture(), { withdrawalWatermark: 1, withdrawn: [hash] });
  assert.equal((await fetch(site)).status, 503);
  activate(root, version);
  assert.equal((await fetch(base + logo.slice(1), { headers })).status, 503);
  const clean = fixture();
  for (const path of [photo, sprite, logo]) delete clean['public' + path];
  delete clean['public/news/other.png'];
  delete clean['public/media/' + release + '/campus/' + id + '.json'];
  delete clean['public/data/' + sample + '/' + school + '/alumni.json'];
  clean['public/media/' + release + '/manifest.json'].universities[id].logo = null;
  const active = publish(root, clean, { withdrawalWatermark: 1, withdrawn: [hash] });
  assert.equal((await fetch(site)).status, 200);
  assert.equal((await fetch(base + photo.slice(1), { headers })).status, 409);
  assert.equal((await fetch(site + '/' + active + photo, { headers })).status, 404);
});

test('pending rights block every alias before any response and can change only at a newer watermark', async t => {
  const { root, site, base } = await setup(t);
  const etag = (await fetch(base + 'rankings')).headers.get('etag');
  const headers = { 'if-none-match': etag };
  const invalid = publish(root, fixture(), { restricted: [hash], withdrawalWatermark: 2 });
  for (const path of ['', '/' + invalid + '/rankings', '/' + invalid + '/credits', '/' + invalid + '/' + school + '/campus',
    '/' + invalid + '/' + school + '/media', '/' + invalid + logo, '/' + invalid + photo, '/' + invalid + sprite]) {
    const response = await fetch(site + path, { headers });
    assert.equal(response.status, 503, path);
    assert.match(response.headers.get('cache-control'), /no-store/);
    assert.deepEqual(await response.json(), { error: 'unavailable' });
  }
  publish(root, fixture(), { restricted: [], withdrawalWatermark: 2 });
  assert.equal((await fetch(site)).status, 503);
  const allowed = publish(root, fixture(), { restricted: [], withdrawalWatermark: 3 });
  assert.equal((await fetch(site + '/' + allowed + logo)).status, 200);
  publish(root, fixture(), { restricted: ['invalid'], withdrawalWatermark: 4 });
  assert.equal((await fetch(site)).status, 503);
  activate(root, allowed);
  assert.equal((await fetch(site)).status, 200);
});

function twoSchools() {
  const files = fixture();
  const second = 'Q990000002';
  const row = { ...files[detail].university, id: second };
  files[catalog + '/ranking.json'].universities.push(row);
  files[catalog + '/manifest.json'].universityCount++;
  files[detail.replace(id, second)] = { ...files[detail], university: row };
  files['public/media/' + release + '/manifest.json'].universities[second] = { logo: null, hero: null };
  return files;
}

test('credit ordering follows the ranking even if the second detail finishes first', async () => {
  const files = twoSchools();
  const { promise, resolve } = Promise.withResolvers();
  const catalogView = await createCatalog({
    version: '0'.repeat(64), release, sample,
    members: new Map(Object.keys(files).map(name => [name, { sha256: hash }])),
    async json(name) {
      if (name === detail) await promise;
      if (name.endsWith('/Q990000002.json')) resolve();
      return files[name];
    },
  });
  const result = await catalogView.get('credits');
  for (const group of [result.names, result.articles]) assert.deepEqual(Object.keys(group), [id, 'Q990000002']);
});

test('same credits revalidate across processes and changed credits replace the entity', async t => {
  const { root } = await setup(t);
  const files = twoSchools();
  const version = publish(root, files);
  async function request(v, tag) {
    const code = [
      "import { createApiServer } from './backend/api/server.mjs'",
      "import { listen } from './tests/api-listen.mjs'",
      "console.log(await listen(createApiServer({ siteRoot: process.argv[1], isolated: true, profiles: {} })))",
    ].join('\n');
    const child = spawn(process.execPath, ['--input-type=module', '-e', code, root], { windowsHide: true });
    try {
      const [address] = await once(child.stdout, 'data');
      const response = await fetch(address.toString().trim() + '/api/v1/site/' + v + '/credits',
        { headers: tag ? { 'if-none-match': tag } : {} });
      return { status: response.status, tag: response.headers.get('etag'), body: await response.text() };
    } finally {
      const closed = once(child, 'exit');
      child.kill();
      await closed;
    }
  }
  const first = await request(version);
  assert.equal(first.status, 200);
  assert.deepEqual(await request(version, first.tag), { status: 304, tag: first.tag, body: '' });
  files[detail].profiles.en.wikiUrl = 'https://example.org/revised';
  const changed = await request(publish(root, files), first.tag);
  assert.equal(changed.status, 200);
  assert.notEqual(changed.tag, first.tag);
  assert.notEqual(changed.body, first.body);
});
