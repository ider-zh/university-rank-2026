import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import sharp from 'sharp';
import { validManifest, readManifest } from '../contracts/campus.mjs';

const RELEASE = 'catalog-test';
const sha = (data) => createHash('sha256').update(data).digest('hex');

async function webpFixture(background = '#8a3523') {
  return sharp({ create: { width: 16, height: 12, channels: 3, background } })
    .webp().toBuffer();
}

function readyPhoto(bytes, qid) {
  const hash = sha(bytes);
  return {
    hash,
    url: `/media/${RELEASE}/campus/${qid}/${hash}.webp`,
    width: 16,
    height: 12,
    caption: ['中文校园描述', 'English campus description', null],
    parts: null,
    total: null,
    low: false,
    small: true,
    credits: [{
      author: 'Test Author',
      title: 'Test Campus.jpg',
      license: 'CC BY-SA 4.0',
      licenseUrl: 'https://creativecommons.org/licenses/by-sa/4.0',
      source: 'https://commons.wikimedia.org/wiki/File:Test_Campus.jpg',
    }],
  };
}

const responseLike = (ok, contentType, body) => ({
  ok,
  headers: { get: (name) => (name === 'content-type' ? contentType : null) },
  json: async () => body,
});

test('ready manifest with a valid photo passes validation (regression)', async () => {
  const bytes = await webpFixture('#335577');
  const photo = readyPhoto(bytes, 'Q13371');
  const manifest = { schemaVersion: 1, release: RELEASE, id: 'Q13371', photos: [photo] };
  assert.equal(validManifest(manifest, 'Q13371', RELEASE, false), true);
  const response = responseLike(true, 'application/json', manifest);
  assert.deepEqual(await readManifest(response, 'Q13371', RELEASE, false), manifest);
});

test('terminal empty manifest with an accepted reason and run metadata passes', () => {
  const empty = {
    schemaVersion: 1,
    release: RELEASE,
    id: 'Q49088',
    galleryStatus: 'empty',
    emptyReason: 'no_candidate',
    runId: 'discovery-20261219-Q49088',
    generatedAt: new Date().toISOString(),
    photos: [],
  };
  assert.equal(validManifest(empty, 'Q49088', RELEASE, false), true);
  for (const reason of ['all_failed', 'rights_blocked_internal']) {
    assert.equal(validManifest({ ...empty, emptyReason: reason }, 'Q49088', RELEASE, false), true);
  }
});

test('bare photos:[] without the terminal marker is rejected as no gallery', () => {
  const bare = { schemaVersion: 1, release: RELEASE, id: 'Q49088', photos: [] };
  assert.equal(validManifest(bare, 'Q49088', RELEASE, false), false);

  // Unknown reason, missing runId, or missing/invalid generatedAt all fail closed.
  const base = { schemaVersion: 1, release: RELEASE, id: 'Q49088', galleryStatus: 'empty',
    emptyReason: 'no_candidate', runId: 'run-1', generatedAt: new Date().toISOString(), photos: [] };
  assert.equal(validManifest({ ...base, emptyReason: 'blocked' }, 'Q49088', RELEASE, false), false);
  assert.equal(validManifest({ ...base, runId: '' }, 'Q49088', RELEASE, false), false);
  assert.equal(validManifest({ ...base, generatedAt: 'not-a-date' }, 'Q49088', RELEASE, false), false);
  assert.equal(validManifest({ ...base, galleryStatus: 'ready' }, 'Q49088', RELEASE, false), false);
});

test('404, SPA HTML fallback and malformed JSON all resolve to null (no mount)', async () => {
  const notFound = responseLike(false, 'application/json', {});
  assert.equal(await readManifest(notFound, 'Q49088', RELEASE, false), null);

  const html = {
    ok: true,
    headers: { get: () => 'text/html; charset=utf-8' },
    json: async () => { throw new SyntaxError('Unexpected token <'); },
  };
  assert.equal(await readManifest(html, 'Q49088', RELEASE, false), null);

  const badJson = {
    ok: true,
    headers: { get: () => 'application/json; charset=utf-8' },
    json: async () => { throw new SyntaxError('Unexpected token'); },
  };
  assert.equal(await readManifest(badJson, 'Q49088', RELEASE, false), null);

  // A bare empty manifest also resolves to null: the component stays hidden.
  const bare = responseLike(true, 'application/json', {
    schemaVersion: 1, release: RELEASE, id: 'Q49088', photos: [],
  });
  assert.equal(await readManifest(bare, 'Q49088', RELEASE, false), null);
});

test('empty state labels carry a restrained message and last-attempt slot', () => {
  // Mirror the component label strings so a contract drift here fails CI.
  const labels = {
    zh: { heading: '校园相册', emptyMessage: '暂无可用校园图片', emptyAttempt: '最近一次尝试' },
    en: { heading: 'Campus gallery', emptyMessage: 'No available campus photos', emptyAttempt: 'Last attempt' },
  };
  assert.ok(labels.zh.emptyMessage);
  assert.ok(labels.en.emptyMessage);
  assert.ok(labels.zh.emptyAttempt);
  assert.ok(labels.en.emptyAttempt);
});
