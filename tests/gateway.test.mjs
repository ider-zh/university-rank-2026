import test from 'node:test';
import assert from 'node:assert/strict';
import { listen as bind } from './api-listen.mjs';
import { createServer, request } from 'node:http';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { gateway } from '../backend/api/path-gateway.mjs';

async function listen(t, server) {
  const url = await bind(server);
  t.after(() => server.close());
  return url;
}

test('gateway pins upstreams to public paths and accepts location only from trusted peers', async t => {
  const requests = [];
  const upstream = await listen(t, createServer((req, res) => {
    requests.push(req.url);
    res.end(JSON.stringify(req.headers));
  }));
  const options = {profile:upstream, news:upstream, status:upstream};
  const url = await listen(t, gateway(options));
  const headers = {authorization:'private', cookie:'private', 'x-unirank-province-code':'11',
    'cf-ipcountry':'CN', 'cf-region-code':'ZJ', 'x-vercel-ip-country-region':'GD'};
  const geo = '/api/v1/geo/province';
  const untrusted = await (await fetch(url + geo, {headers})).json();
  for (const name of Object.keys(headers)) assert.equal(untrusted[name], undefined);
  const trusted = await listen(t, gateway({...options, trustedPeers:['127.0.0.1']}));
  const cdn = await (await fetch(trusted + geo, {headers})).json();
  assert.equal(cdn['cf-region-code'], 'ZJ');
  assert.equal(cdn['x-unirank-province-code'], undefined);
  assert.equal(cdn['x-vercel-ip-country-region'], undefined);
  assert.equal((await fetch(url + '/api/v1/operations', {method:'POST'})).status, 405);
  assert.equal((await fetch(url + '/sign')).status, 404);
  for (const path of [upstream + geo, '//' + new URL(upstream).host + geo, '/\\host' + geo]) {
    const res = await new Promise((resolve,reject) =>
      request(url, {path}, resolve).on('error',reject).end());
    assert.equal(res.statusCode, 400);
    res.resume();
  }
  await fetch(url + '/api/v1/schools/Q2/news?cursor=abc');
  assert.deepEqual(requests, [geo, geo, '/api/v1/schools/Q2/news?cursor=abc']);
});

test('operations headers override permissive upstream policy only on the status route', async t => {
  const upstream = await listen(t, createServer((req, res) => {
    res.writeHead(req.url.includes('?fail') ? 503 : 200, {
      'CaChe-ConTrol': 'public, max-age=600',
      'X-rObOts-tAg': 'index, follow',
      'CDN-Cache-Control': 'public, max-age=600',
      'Surrogate-Control': 'max-age=600',
      'Expires': 'Wed, 01 Jan 2031 00:00:00 GMT',
      'Content-Type': 'application/json',
    });
    res.end('{}');
  }));
  const url = await listen(t, gateway({status:upstream, news:upstream}));
  for (const [method, query, expected] of [
    ['GET', '', 200], ['HEAD', '', 200], ['GET', '?fail', 503],
    ['GET', '?bad=\\', 400], ['POST', '', 405],
  ]) {
    const response = await fetch(url + '/api/v1/operations' + query, {method});
    assert.equal(response.status, expected);
    assert.equal(response.headers.get('cache-control'), 'private, no-store');
    assert.equal(response.headers.get('x-robots-tag'), 'noindex, nofollow');
    assert.equal(response.headers.get('cdn-cache-control'), null);
    assert.equal(response.headers.get('surrogate-control'), null);
    assert.equal(response.headers.get('expires'), null);
    assert.match(response.headers.get('content-type'), /^application\/json/);
    await response.text();
  }
  const news = await fetch(url + '/api/v1/schools/Q2/news');
  assert.equal(news.headers.get('cache-control'), 'public, max-age=600');
  assert.equal(news.headers.get('cdn-cache-control'), 'public, max-age=600');
  assert.equal(news.headers.get('x-robots-tag'), 'index, follow');
  await news.text();
});

test('withdrawn albums disappear immediately and failed status requests stay private', async t => {
  const campus = mkdtempSync(join(tmpdir(), 'albums-'));
  t.after(() => rmSync(campus, {recursive:true,force:true}));
  const stopped = createServer();
  const status = await listen(t, stopped);
  const url = await listen(t, gateway({campus, status}));
  stopped.close();
  const path = url + '/api/campus/v1/updates/Q2';
  const photo = {id:'Q2', photos:[{caption:['校园','Campus','キャンパス']}]};
  const file = join(campus, 'Q2.json');
  writeFileSync(file, JSON.stringify(photo));
  const result = await fetch(path);
  assert.equal(result.headers.get('cache-control'), 'no-store');
  assert.deepEqual(await result.json(), photo);
  rmSync(file);
  assert.equal((await fetch(path)).status, 404);
  assert.equal((await fetch(path, {method:'POST'})).status, 405);
  const failure = await fetch(url + '/api/v1/operations');
  assert.equal(failure.status, 502);
  assert.match(failure.headers.get('x-robots-tag'), /noindex/);
  assert.match(failure.headers.get('cache-control'), /no-store/);
});
