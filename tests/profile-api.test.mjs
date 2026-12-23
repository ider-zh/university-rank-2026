import test from 'node:test';
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { readdirSync } from 'node:fs';
import { validateSchoolProfile } from '../src/lib/school-profile.mjs';
import { createApiServer } from '../backend/api/server.mjs';
import { ProfileStore } from '../backend/profiles/store.mjs';
import {
  isTrustedPeer,
  normalizeChinaProvince,
  provinceFromGateway,
} from '../backend/api/province.mjs';

const RELEASE = 'catalog-test-20261222';
const QID = 'Q13371';

function profile(qid = QID, release = RELEASE) {
  const locale = (language, descriptionMd) => ({
    descriptionMd,
    infobox: [
      { key: 'name', label: language === 'zh' ? '名称' : 'Name', valueMd: `**${qid} ${language}**` },
      { key: 'website', label: 'Website', valueMd: 'https://example.edu' },
    ],
  });
  return {
    schemaVersion: 'school-profile-v1',
    release,
    qid,
    evidenceSecret: 'must-not-be-served',
    locales: {
      zh: locale('zh', '中文简介。'),
      en: locale('en', 'English introduction.'),
      ja: locale('ja', '日本語の紹介。'),
    },
  };
}

function writeJson(file, value) {
  mkdirSync(join(file, '..'), { recursive: true });
  writeFileSync(file, JSON.stringify(value));
}

async function listen(server) {
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return `http://127.0.0.1:${server.address().port}`;
}

test('profile API serves only the public locale contract with ETag and validation errors', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'profile-api-'));
  const cacheDir = join(dir, 'last-good');
  const root = join(dir, 'public');
  writeJson(join(root, 'school-profiles/v1', RELEASE, `${QID}.json`), profile());
  const store = new ProfileStore({ root, release: RELEASE, cacheDir });
  const server = createApiServer({ profiles: store, geo: { trustedProxies: ['127.0.0.1/32'] } });
  const base = await listen(server);
  t.after(() => {
    server.close();
    rmSync(dir, { recursive: true, force: true });
  });

  const url = `${base}/api/v1/universities/${QID}/profile`;
  const first = await fetch(url);
  assert.equal(first.status, 200);
  assert.equal(first.headers.get('content-type'), 'application/json; charset=utf-8');
  assert.match(first.headers.get('cache-control'), /max-age=60/);
  assert.equal(first.headers.get('x-profile-fallback'), null);
  const etag = first.headers.get('etag');
  assert.match(etag, /^"[0-9a-f]{64}"$/);
  const body = await first.json();
  assert.deepEqual(Object.keys(body), ['schemaVersion', 'release', 'qid', 'locales']);
  assert.equal(body.evidenceSecret, undefined);
  assert.deepEqual(Object.keys(body.locales.zh), ['descriptionMd', 'infobox']);
  assert.deepEqual(body.locales.zh.infobox[0], { key: 'name', label: '名称', valueMd: `**${QID} zh**` });

  const cached = await fetch(url, { headers: { 'If-None-Match': etag } });
  assert.equal(cached.status, 304);
  assert.equal(cached.headers.get('etag'), etag);

  for (const bad of ['Q01', 'Q013371', '13371', 'Q13371/extra']) {
    const response = await fetch(`${base}/api/v1/universities/${bad}/profile`);
    assert.equal(response.status, 404, bad);
  }
  assert.equal((await fetch(`${base}/api/v1/universities/Q999/profile`)).status, 404);
  assert.equal((await fetch(url, { method: 'POST' })).status, 405);
  assert.equal((await fetch(`${base}/api/v1/unknown`)).status, 404);
});

test('profile API keeps the last qualified version when a replacement is invalid, including restart', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'profile-fallback-'));
  const cacheDir = join(dir, 'last-good');
  const root = join(dir, 'public');
  const file = join(root, 'school-profiles/v1', RELEASE, `${QID}.json`);
  writeJson(file, profile());

  const firstStore = new ProfileStore({ root, release: RELEASE, cacheDir });
  const firstServer = createApiServer({ profiles: firstStore });
  const base = await listen(firstServer);
  const first = await fetch(`${base}/api/v1/universities/${QID}/profile`);
  assert.equal(first.status, 200);
  const good = await first.json();
  await new Promise((resolve) => firstServer.close(resolve));

  writeFileSync(file, '{broken json');
  const secondStore = new ProfileStore({ root, release: RELEASE, cacheDir });
  const secondServer = createApiServer({ profiles: secondStore });
  const secondBase = await listen(secondServer);
  t.after(() => {
    secondServer.close();
    rmSync(dir, { recursive: true, force: true });
  });

  const response = await fetch(`${secondBase}/api/v1/universities/${QID}/profile`);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('x-profile-fallback'), 'last-good');
  assert.deepEqual(await response.json(), good);
});

test('profile API falls back to qualified legacy introductions without source metadata', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'profile-legacy-'));
  const root = join(dir, 'public');
  writeJson(join(root, 'content', RELEASE, 'Q49088.json'), {
    schemaVersion: '1.0.0',
    release: RELEASE,
    id: 'Q49088',
    status: 'ai-generated-source-grounded-unreviewed',
    sourceHash: 'internal-hash',
    sourceUrls: ['https://example.org/source'],
    usage: { total_tokens: 1 },
    introductions: {
      zh: { text: '旧版中文简介。', sources: ['zh.lead'] },
      en: { text: 'Legacy English introduction.', sources: ['en.lead'] },
    },
  });
  const store = new ProfileStore({ root, release: RELEASE });
  const server = createApiServer({ profiles: store });
  const base = await listen(server);
  t.after(() => {
    server.close();
    rmSync(dir, { recursive: true, force: true });
  });

  const response = await fetch(`${base}/api/v1/universities/Q49088/profile`);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('x-profile-fallback'), 'legacy-introductions');
  const body = await response.json();
  assert.equal(body.profileVersion, 'legacy-introductions-v1');
  assert.equal(body.locales.zh.descriptionMd, '旧版中文简介。');
  assert.deepEqual(body.locales.ja, undefined);
  assert.equal(body.sourceUrls, undefined);
  assert.equal(body.usage, undefined);
  assert.equal(body.sourceHash, undefined);
});

test('pinned current release uses qualified introductions on cold and warm reads only for missing profiles', async (t) => {
  const root = mkdtempSync(join(tmpdir(), 'profile-pinned-'));
  const store = new ProfileStore({ root, release: RELEASE, cacheDir: join(root, 'cache') });
  const server = createApiServer({ profiles: store });
  const base = await listen(server);
  t.after(() => {
    server.close();
    rmSync(root, { recursive: true, force: true });
  });

  const qid = 'Q49117';
  const legacy = {
    schemaVersion: '1.0.0', release: RELEASE, id: qid,
    status: 'ai-generated-source-grounded-unreviewed',
    introductions: { zh: { text: 'Intro.' }, en: { text: 'Legacy introduction.' } },
  };
  const old = 'catalog-older';
  const url = `${base}/api/v1/universities/${qid}/profile`;
  const pinned = `${url}?release=${RELEASE}`;
  const file = store.legacyFile(RELEASE, qid);
  writeJson(file, legacy);
  writeJson(store.profileFile(old, qid), profile(qid, old));
  for (const attempt of ['cold', 'warm']) {
    const response = await fetch(pinned);
    assert.equal(response.status, 200, attempt);
    assert.equal(response.headers.get('x-profile-fallback'), 'legacy-introductions');
    const body = await response.json();
    assert.equal(body.release, RELEASE);
    assert.equal(body.qid, qid);
    assert.equal(body.locales.en.descriptionMd, 'Legacy introduction.');
  }
  for (const bad of [{ release: old }, { id: QID }, { status: 'draft' }, { introductions: {} }]) {
    writeJson(file, { ...legacy, ...bad });
    assert.equal((await fetch(pinned)).status, 404);
  }

  writeJson(file, legacy);
  writeJson(store.profileFile(RELEASE, qid), { broken: true });
  assert.equal((await fetch(pinned)).status, 503);
  assert.equal(new ProfileStore({ root, release: RELEASE }).get(qid, { release: RELEASE }).status, 503);
  writeJson(store.legacyFile('other', qid), { ...legacy, release: 'other' });
  assert.equal((await fetch(`${url}?release=other`)).status, 404);
  writeJson(store.profileFile(RELEASE, qid), profile(qid));
  assert.equal((await (await fetch(pinned)).json()).schemaVersion, 'school-profile-v1');
});

test('committed pilot profiles contain only the public school-profile-v1 shape', () => {
  const release = JSON.parse(readFileSync(resolve('src/data/catalog.json'), 'utf8')).release;
  const dir = resolve('public/school-profiles/v1', release);
  let files = [];
  try {
    files = readdirSync(dir).filter((name) => /^Q[1-9]\d*\.json$/.test(name));
  } catch {
    return;
  }
  assert.ok(files.length >= 12, `expected the 12-school pilot, found ${files.length}`);
  for (const file of files) {
    const qid = file.replace('.json', '');
    const raw = JSON.parse(readFileSync(join(dir, file), 'utf8'));
    const result = validateSchoolProfile(raw, { release, qid });
    assert.equal(result.ok, true, `${file}: ${JSON.stringify(result.issues)}`);
    assert.deepEqual(Object.keys(raw), ['schemaVersion', 'release', 'qid', 'locales'], file);
    for (const locale of ['zh', 'en', 'ja']) {
      assert.deepEqual(Object.keys(raw.locales[locale]), ['descriptionMd', 'infobox'], `${file}:${locale}`);
    }
  }
});

test('province endpoint fails closed for spoofed headers and never returns the address', async (t) => {
  const dir = mkdtempSync(join(tmpdir(), 'province-api-'));
  const server = createApiServer({
    profiles: new ProfileStore({ root: join(dir, 'empty'), release: RELEASE }),
    geo: {
      trustedProxies: ['10.0.0.0/8', '127.0.0.1/32'],
      gatewayRewriteVerified: true,
    },
  });
  const base = await listen(server);
  const untrustedServer = createApiServer({
    profiles: new ProfileStore({ root: join(dir, 'empty'), release: RELEASE }),
    geo: { trustedProxies: [] },
  });
  const untrustedBase = await listen(untrustedServer);
  t.after(() => {
    server.close();
    untrustedServer.close();
    rmSync(dir, { recursive: true, force: true });
  });

  const untrusted = await fetch(`${untrustedBase}/api/v1/geo/province`, {
    headers: {
      'X-Forwarded-For': '1.2.3.4',
      'X-Unirank-Province-Code': '33',
      'CF-Region-Code': 'ZJ',
    },
  });
  assert.equal(untrusted.status, 200);
  assert.equal(untrusted.headers.get('cache-control'), 'no-store');
  const empty = await untrusted.json();
  assert.equal(empty.province, null);
  assert.equal(empty.provinceId, null);
  assert.equal(JSON.stringify(empty).includes('1.2.3.4'), false);

  const trusted = await fetch(`${base}/api/v1/geo/province`, {
    headers: { 'X-Unirank-Province-Code': '33' },
  });
  assert.deepEqual(await trusted.json(), {
    province: '浙江',
    provinceId: '33',
    provinceCode: '33',
    isoCode: 'CN-ZJ',
    countryCode: 'CN',
    source: 'trusted_gateway',
  });

  const vercel = await fetch(`${base}/api/v1/geo/province`, {
    headers: {
      'X-Vercel-IP-Country': 'CN',
      'X-Vercel-IP-Country-Region': 'ZJ',
    },
  });
  assert.equal((await vercel.json()).provinceId, '33');

  const foreign = await fetch(`${base}/api/v1/geo/province`, {
    headers: { 'CF-IPCountry': 'US', 'CF-Region-Code': 'CA' },
  });
  assert.equal((await foreign.json()).province, null);
});

test('province normalization and trusted CIDR matching cover gateway formats', () => {
  assert.deepEqual(normalizeChinaProvince('CN-33'), { adcode: '33', iso: 'ZJ', name: '浙江' });
  assert.deepEqual(normalizeChinaProvince('zj'), { adcode: '33', iso: 'ZJ', name: '浙江' });
  assert.deepEqual(normalizeChinaProvince('浙江省'), { adcode: '33', iso: 'ZJ', name: '浙江' });
  assert.equal(normalizeChinaProvince('99'), null);
  assert.equal(normalizeChinaProvince('ZJ', 'US'), null);
  assert.equal(isTrustedPeer('10.20.30.40', ['10.0.0.0/8']), true);
  assert.equal(isTrustedPeer('11.20.30.40', ['10.0.0.0/8']), false);
  assert.equal(isTrustedPeer('::ffff:127.0.0.1', ['127.0.0.1/32']), true);
  assert.equal(provinceFromGateway({ 'x-unirank-province-code': '33' }, {
    remoteAddress: '127.0.0.1', trustedProxies: [],
  }).province, null);

  const gatewayOptions = {
    remoteAddress: '127.0.0.1',
    trustedProxies: ['127.0.0.1/32'],
  };
  assert.equal(provinceFromGateway({ 'x-unirank-province-code': '33' }, gatewayOptions).province, null);
  assert.equal(
    provinceFromGateway({ 'x-unirank-province-code': '33' }, {
      ...gatewayOptions,
      gatewayRewriteVerified: true,
    }).provinceId,
    '33',
  );
  assert.equal(
    provinceFromGateway({ 'x-vercel-ip-country-region': 'ZJ' }, gatewayOptions).provinceId,
    '33',
  );
});
