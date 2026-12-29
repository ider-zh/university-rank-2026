import assert from 'node:assert/strict';
import test from 'node:test';
import { previewApi, readPreviewApi } from '../src/lib/dev-api.mjs';

const news = '/api/v1/schools/Q13371/news';
const media = '/api/v1/universities/Q13371/';
const status = '/api/v1/status/social-media';
const profile = '/api/v1/universities/Q13371/profile?release=catalog-20260913T072051Z';
async function send(url, method = 'GET', headers = {}) {
  const res = {
    writeHead(code, fields) { this.code = code; this.fields = fields; return this; },
    end(body) { this.body = body; },
  };
  await readPreviewApi({ url, method, headers }, res, () => { res.next = true; });
  return res;
}

test('preview relays only frontend reads and keeps the raw query and response body', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => new Response('{"v":1}\n', {
    headers: { 'Content-Type': 'application/json', 'Set-Cookie': 'test=1', 'Cache-Control': 'no-store' },
  }));
  for (const path of [news, news + '?cursor=a%2Fb%2B%3D', profile, '/api/v1/operations',
    media+'social', media+'videos', media+'video-series/PL_example-42', status,
    '/api/campus/v1/updates/Q168756', '/api/v1/geo/province']) {
    const res = await send(path, 'GET', { cookie: 'test', authorization: 'test', host: 'test', 'x-forwarded-for': 'test' });
    const [target, options] = request.mock.calls.at(-1).arguments;
    assert.equal(target, 'https://api.unirank.net' + path);
    assert.equal(options.redirect, 'error');
    assert.deepEqual(options.headers, {});
    assert.deepEqual(res.fields, { 'content-type': 'application/json',
      ...(path === '/api/v1/operations' || path === status
        ? { 'cache-control': 'private, no-store', 'x-robots-tag': 'noindex, nofollow' }
        : { 'cache-control': 'no-store' }) });
    assert.equal(res.body.toString(), '{"v":1}\n');
  }
});

test('operations stays private even on upstream cache hits and failures', async t => {
  const url = '/api/v1/operations';
  const headers = { 'cache-control': 'public, max-age=600', 'x-robots-tag': 'index, follow' };
  const request = t.mock.method(globalThis, 'fetch', async () => new Response(null, { headers }));
  assert.deepEqual((await send(news)).fields, headers);
  const check = async (status, method, path = url) => {
    const result = await send(path, method);
    assert.equal(result.code, status);
    assert.equal(result.fields['cache-control'], 'private, no-store');
    assert.equal(result.fields['x-robots-tag'], 'noindex, nofollow');
    for (const key of ['cdn-cache-control', 'surrogate-control', 'expires']) assert(!(key in result.fields));
  };
  for (const status of [200, 304, 404, 503]) {
    request.mock.mockImplementation(async () => new Response(null, { status, headers: {
      ...headers, 'cdn-cache-control': 'public', 'surrogate-control': 'max-age=600', expires: 'tomorrow',
    } }));
    await check(status, 'GET');
    await check(status, 'HEAD');
  }
  await check(405, 'POST');
  await check(404, 'GET', url + '?debug=1');
  request.mock.mockImplementation(async () => { throw new TypeError('offline'); });
  await check(502, 'GET');
  request.mock.mockImplementation(async () => { throw new DOMException('timeout', 'TimeoutError'); });
  await check(504, 'GET');
});

test('preview declines other API targets, unsupported queries and writes', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => assert.fail());
  for (const path of ['/api/other', news + '?url=https://example.org', news + '?cursor=x&extra=y',
    media+'social?preview=1', media+'videos/extra', media+'video-series/%2e%2e', status+'?debug=1',
    profile + '&release=other', '/api/campus/v1/updates/Q0', '/api/v1/operations/extra']) {
    assert.equal((await send(path)).code, 404);
  }
  for (const method of ['POST', 'PUT', 'DELETE', 'PATCH']) assert.equal((await send(news, method)).code, 405);
  assert.equal((await send('/zh/')).next, true);
  assert.equal(request.mock.callCount(), 0);
});

test('preview preserves HEAD, validation, 404 and unavailable responses', async t => {
  const tag = '"sample"';
  const request = t.mock.method(globalThis, 'fetch', async () => new Response(null, { status: 304, headers: { ETag: tag } }));
  const cached = await send(profile, 'HEAD', { 'if-none-match': tag });
  assert.equal(request.mock.calls[0].arguments[1].method, 'HEAD');
  assert.deepEqual(request.mock.calls[0].arguments[1].headers, { 'if-none-match': tag });
  assert.equal(cached.code, 304);
  assert.equal(cached.fields.etag, tag);
  assert.equal(cached.body, undefined);
  request.mock.mockImplementation(async () => Response.json({ error: 'not_found' }, { status: 404 }));
  const missing = await send(profile);
  assert.equal(missing.code, 404);
  assert.equal(JSON.parse(missing.body).error, 'not_found');
  request.mock.mockImplementation(async () => { throw new TypeError('offline'); });
  assert.equal((await send(news)).code, 502);
  request.mock.mockImplementation(async () => { throw new DOMException('timeout', 'TimeoutError'); });
  assert.equal((await send(news)).code, 504);
});

test('the static operations panel uses the same origin only in the dev server', async () => {
  const handlers = [];
  previewApi(new URL('../', import.meta.url)).configureServer({
    middlewares: { use(fn) { handlers.push(fn); } },
  });
  const page = { method: 'GET', url: '/system/status' };
  const panel = handlers.at(-1);
  const headers = {};
  await panel(page, { setHeader(key, value) { headers[key] = value; } }, () => {});
  assert.equal(page.url, '/system/status.html');
  assert.equal(headers['Cache-Control'], 'no-store');
  assert.equal(headers['X-Robots-Tag'], 'noindex, nofollow');
  let script;
  await panel({ method: 'GET', url: '/system/panel.js?v=1' }, {
    writeHead(code) { assert.equal(code, 200); },
    end(body) { script = body; },
  }, assert.fail);
  assert.match(script, /fetch\(['"]\/api\/v1\/operations['"]/);
  assert.match(script, /fetch\(['"]\/api\/v1\/status\/social-media['"]/);
  assert.doesNotMatch(script, /https:\/\/api\.unirank\.net\/api\/v1\/operations/);
});
