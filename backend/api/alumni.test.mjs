import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { createServer } from 'node:http';
import { dirname, join } from 'node:path';
import { tmpdir } from 'node:os';
import { mkdirSync, mkdtempSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import sharp from 'sharp';
import { validAlumniSchool } from '../../contracts/alumni.mjs';
import { listen } from '../../tests/api-listen.mjs';
import { digest } from './site-snapshot.mjs';
import { createApiServer } from './server.mjs';
import { gateway } from './path-gateway.mjs';

const release = 'catalog-20260101T000000Z', sample = 'sample-20260101T000000Z';
const names = { en: 'Example', zh: '示例', ja: 'サンプル' };
const descriptions = { en: 'Writer', zh: '作家', ja: '著述家' };
const index = 'src/data/alumni.json';
const route = '/universities/Q1/alumni';
const origin = 'https://www.unirank.net';
const webp = height => sharp({ create: { width: 480, height, channels: 3, background: 'white' } }).webp().toBuffer();
const bytes = await webp(150);

function row(n, universityId = 'Q1', body = bytes) {
  const sha256 = digest(body);
  const sprite = { key: 'alumni/v1/' + universityId + '/' + sha256 + '.webp',
    sha256, bytes: body.length, width: 480, height: Math.ceil(n / 4) * 150 };
  const people = Array.from({ length: n }, (_, i) => ({
    id: 'Q' + (100 + i), names: { en: names.en }, descriptions: { ...descriptions }, relationshipVerified: true,
    creditId: digest(String(i)), rect: { x: i % 4 * 120, y: Math.floor(i / 4) * 150, width: 120, height: 150 },
  }));
  const credits = people.map(({ creditId, id }) => ({
    creditId, title: id + '.jpg', sourceUrl: 'https://commons.wikimedia.org/wiki/File:' + id + '.jpg',
    author: 'Example', license: 'CC0', licenseUrl: 'https://creativecommons.org/publicdomain/zero/1.0/',
    modifications: 'Cropped, resized and combined into a WebP image.',
  }));
  return { universityId, sprite, people, credits };
}

test('alumni contract binds each tile, translation and credit to the ordered school roster', () => {
  for (const n of [0, 1, 4, 5, 15, 16, 17]) assert.equal(validAlumniSchool(row(n), 'Q1'), n > 0 && n <= 16);
  const pd = row(1);
  pd.credits[0].license = 'Public domain';
  pd.credits[0].licenseUrl = pd.credits[0].sourceUrl + '#Licensing';
  assert(validAlumniSchool(pd, 'Q1'));
  for (const change of [
    r => r.universityId = 'Q2', r => r.people[0].relationshipVerified = false,
    r => r.people[0].id = r.people[1].id, r => r.people[0].descriptions.ja = ' ',
    r => r.people[0].names = {}, r => r.people[0].rect.x++, r => r.people[0].evidence = 'internal',
    r => r.credits.reverse(), r => r.credits.pop(), r => r.credits[0].licenseUrl = 'javascript:alert(1)',
    r => r.credits[0].sourceUrl = 'https://commons.wikimedia.org.evil.test/wiki/File:X',
    r => r.credits[0].reason = 'internal', r => r.sprite.key = r.sprite.key.replace('Q1', 'Q2'),
    r => r.sprite.height++, r => r.sprite.bytes = 2 ** 22, r => r.sprite.sha256 = '0'.repeat(64),
  ]) {
    const school = row(2);
    change(school);
    assert.equal(validAlumniSchool(school, 'Q1'), false, String(change));
  }
});

function activate(root, version) {
  writeFileSync(join(root, 'next.json'), JSON.stringify({ version }));
  renameSync(join(root, 'next.json'), join(root, 'current.json'));
}

function publish(root, schools, policy = {}) {
  const universities = ['Q1', 'Q2'].map(id => ({ id, names, sourceRank: 1, sourceScore: 1,
    metrics: { academic: 1, reputation: 1, financial: 1, faculty: 1, alumnus: 1 } }));
  const data = 'public/data/' + release;
  const files = {
    'src/data/catalog.json': { release }, 'src/data/release.json': { release: sample },
    'src/data/site.json': { coverId: null, display: {} }, 'src/data/nearby-credits.json': [],
    [data + '/manifest.json']: { release, universityCount: 2, subjects: [] },
    [data + '/ranking.json']: { release, universities },
    ['public/data/' + sample + '/ranking/core.json']: { release: sample, universities: [] },
    ['public/media/' + release + '/manifest.json']: { release, universities: { Q1: {}, Q2: {} } },
  };
  for (const university of universities) {
    const profile = { infobox: [], externalRankings: [] };
    files[data + '/universities/' + university.id + '.json'] =
      { release, university, profiles: { en: profile, zh: profile } };
  }
  if (schools) files[index] = { schema: 1, release, schools };
  const entries = Object.entries(files).map(([name, item]) => [name, Buffer.from(JSON.stringify(item))]);
  const manifest = JSON.stringify({ schema: 1, scope: 'isolated', sample, catalog: release,
    withdrawalWatermark: 0, withdrawn: [], ...policy,
    files: entries.map(([name, body]) => ({ name, size: body.length, sha256: digest(body) })) });
  const version = digest(manifest);
  const dir = join(root, 'releases', version);
  for (const [name, body] of entries) {
    mkdirSync(dirname(join(dir, name)), { recursive: true });
    writeFileSync(join(dir, name), body);
  }
  writeFileSync(join(dir, 'manifest.json'), manifest);
  activate(root, version);
  return version;
}

async function setup(t) {
  const root = mkdtempSync(join(tmpdir(), 'alumni-'));
  const socket = process.platform === 'win32' ? '\\\\.\\pipe\\alumni-' + process.pid : join(root, 's3.sock');
  const requests = [];
  const store = createServer((req, res) => {
    requests.push([req.method, req.url]);
    res.setHeader('Content-Type', 'image/webp');
    store.reply(res);
  });
  store.reply = res => res.end(bytes);
  store.listen(socket);
  await once(store, 'listening');
  process.env.UNIRANK_ALUMNI_SOCKET = socket;
  const api = createApiServer({ siteRoot: root, isolated: true, profiles: {} });
  const proxy = gateway({ profile: await listen(api) });
  const host = await listen(proxy);
  const site = host + '/api/v1/site';
  t.after(() => {
    delete process.env.UNIRANK_ALUMNI_SOCKET;
    for (const server of [store, api, proxy]) server.close();
    rmSync(root, { recursive: true, force: true });
  });
  return { root, store, host, site, requests, publish: (...args) => site + '/' + publish(root, ...args) };
}

test('text alumni expose only verified names and disappear on withdrawal without storage reads', async t => {
  const { site, requests, publish } = await setup(t);
  const person = { id: 'Q100', names, relationshipVerified: true };
  const school = { universityId: 'Q1', people: [person], reviewedThrough: 2, sprite: null, credits: [] };
  for (const change of [
    r => delete r.reviewedThrough, r => r.reviewedThrough = 0, r => r.reviewedThrough = 1.5,
    r => r.people.push(r.people[0]), r => r.people[0].relationshipVerified = 'true',
    r => r.people[0].names.zh = ' ', r => r.people[0].evidence = 'private',
    r => r.people[0].descriptions = descriptions, r => r.credits.push({}), r => delete r.sprite,
  ]) {
    const invalid = structuredClone(school);
    change(invalid);
    assert.equal(validAlumniSchool(invalid, 'Q1'), false, String(change));
  }
  const other = { ...school, universityId: 'Q2', people: [{ ...person, relationshipVerified: false }] };
  const base = publish({ Q1: school, Q2: other });
  assert.deepEqual((await (await fetch(site)).json()).alumniIds, ['Q1']);
  assert.deepEqual(await (await fetch(base + route)).json(),
    { release, universityId: 'Q1', people: [person], sprite: null });
  assert.deepEqual((await (await fetch(base + '/credits')).json()).alumni, []);
  assert.equal((await fetch(base + route.replace('Q1', 'Q2'))).status, 404);
  assert.equal((await fetch(base + '/media/alumni/Q1/' + digest(bytes) + '.webp')).status, 404);
  const next = publish({ Q2: row(1, 'Q2') });
  assert.equal((await fetch(base + route)).status, 409);
  assert.equal((await fetch(next + route)).status, 404);
  assert.deepEqual(requests, []);
});

test('gateway serves only the active roster, attributions and exact private sprite', async t => {
  const { host, site, requests, publish, store } = await setup(t);
  const school = row(2), other = row(1, 'Q2');
  other.people[0].reason = 'internal';
  const base = publish({ Q1: school, Q2: other });
  assert.deepEqual((await (await fetch(site)).json()).alumniIds, ['Q1']);
  const headers = { origin };
  const response = await fetch(base + route, { headers });
  assert.match(response.headers.get('cache-control'), /must-revalidate/);
  const { sprite, ...rest } = await response.json();
  assert.deepEqual(rest, { release, universityId: 'Q1', people: school.people });
  const url = host + sprite.url;
  assert.equal(url, base + '/media/alumni/Q1/' + digest(bytes) + '.webp');
  const credits = await (await fetch(base + '/credits')).json();
  assert.deepEqual(credits.alumni, school.people.map(({ id, names }, i) =>
    ({ universityId: 'Q1', personId: id, names, ...school.credits[i] })));
  for (const path of [base + route.replace('Q1', 'Q2'), base + route.replace('Q1', 'Q3'),
    url.replace('Q1', 'Q2'), url.replace(digest(bytes), '0'.repeat(64))]) assert.equal((await fetch(path)).status, 404);
  assert.equal((await fetch(url + '?key=test')).status, 400);
  assert.equal((await fetch(url, { method: 'OPTIONS', headers })).status, 204);
  assert.equal((await fetch(url, { method: 'POST' })).status, 405);
  assert.deepEqual(requests, []);
  const image = await fetch(url, { headers });
  assert.equal(image.headers.get('content-type'), 'image/webp');
  assert.equal(image.headers.get('cache-control'), 'private, no-store');
  assert.equal(image.headers.get('access-control-allow-origin'), origin);
  assert.deepEqual(Buffer.from(await image.arrayBuffer()), bytes);
  assert.deepEqual(requests, [['GET', '/' + school.sprite.key]]);
  const head = await fetch(url, { method: 'HEAD', headers: { origin: origin + '.test' } });
  assert.equal(head.status, 200);
  assert.equal(head.headers.get('access-control-allow-origin'), null);
  assert.equal(await head.text(), '');
  headers['if-none-match'] = image.headers.get('etag');
  assert.equal((await fetch(url, { headers })).status, 304);
  for (const reply of [
    res => res.end(Buffer.alloc(bytes.length)), res => res.end(bytes.subarray(1)),
    res => res.writeHead(302, { location: '/private' }).end(), res => res.writeHead(503).end('private'),
    res => res.writeHead(200, { 'content-type': 'image/png' }).end(bytes),
    res => res.writeHead(200, { 'content-length': bytes.length }).write(bytes.subarray(0, 1)),
  ]) {
    store.reply = reply;
    const failure = await fetch(url, { headers });
    assert.equal(failure.status, 503);
    assert.deepEqual(await failure.json(), { error: 'unavailable' });
  }
  store.reply = res => res.writeHead(404).end();
  assert.equal((await fetch(url)).status, 404);
  assert.equal((await fetch(base + '/rankings')).status, 200);
  const wrong = await webp(300);
  store.reply = res => res.end(wrong);
  const next = publish({ Q1: row(1, 'Q1', wrong) });
  assert.equal((await fetch(next + '/media/alumni/Q1/' + digest(wrong) + '.webp')).status, 503);
});

test('withdrawal during a read defeats stale ETags, cached credits and rollback', async t => {
  const { root, store, host, site, requests, publish } = await setup(t);
  const schools = { Q1: row(1), Q2: row(1, 'Q2') };
  const next = publish(schools, { withdrawalWatermark: 1, withdrawn: [digest(bytes)] });
  const base = publish(schools);
  const url = host + (await (await fetch(base + route)).json()).sprite.url;
  assert.equal((await (await fetch(base + '/credits')).json()).alumni.length, 2);
  const headers = { 'if-none-match': '"' + digest(bytes) + '"' };
  const { promise, resolve } = Promise.withResolvers();
  store.reply = resolve;
  const pending = fetch(url, { headers });
  const res = await promise;
  activate(root, next.split('/').at(-1));
  res.end(bytes);
  assert.equal((await pending).status, 409);
  for (const path of [url, base + route, base + '/credits']) assert.equal((await fetch(path, { headers })).status, 409);
  assert.deepEqual((await (await fetch(site)).json()).alumniIds, []);
  assert.deepEqual((await (await fetch(next + '/credits')).json()).alumni, []);
  for (const path of [next + route, next + route.replace('Q1', 'Q2'), url.replace(base, next)]) {
    assert.equal((await fetch(path, { headers })).status, 404);
  }
  activate(root, base.split('/').at(-1));
  assert.equal((await fetch(url)).status, 503);
  assert.equal(requests.length, 1);
});

test('absent, restricted or corrupt alumni partition preserves other site routes', async t => {
  const { root, site, publish } = await setup(t);
  const absent = publish();
  assert.equal((await fetch(absent + route)).status, 404);
  const restricted = publish({ Q1: row(1) }, { withdrawalWatermark: 1, restricted: [digest(bytes)] });
  assert.equal((await fetch(restricted + route)).status, 404);
  const broken = publish({ Q1: row(1) }, { withdrawalWatermark: 2, restricted: [] });
  writeFileSync(join(root, 'releases', broken.split('/').at(-1), index), '{}');
  assert.equal((await fetch(broken + route)).status, 503);
  assert.deepEqual((await (await fetch(site)).json()).alumniIds, []);
  assert.deepEqual((await (await fetch(broken + '/credits')).json()).alumni, []);
  assert.equal((await fetch(broken + '/rankings')).status, 200);
});
