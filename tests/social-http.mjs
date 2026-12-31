import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { once } from 'node:events';
import { join } from 'node:path';
import { createApiServer } from '../backend/api/server.mjs';
import { gateway } from '../backend/api/path-gateway.mjs';
import { socialHandler } from '../backend/api/social.mjs';
import { videos, accounts as parseAccounts } from '../frontend/src/lib/school-media.ts';
import { readPreviewApi } from '../frontend/src/lib/dev-api.mjs';

const [, , exchange, root, first, second] = process.argv;
const servers = [];
async function serve(server) {
  servers.push(server);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  return 'http://127.0.0.1:' + server.address().port;
}
const socialRoot = join(root, 'public');
const school = '/api/v1/universities/Q1/';
const status = '/api/v1/status/social-media';
const origin = 'https://www.unirank.net';
try {
  const profile = await serve(createApiServer({ socialRoot, isolated: true }));
  const production = await serve(createApiServer({ socialRoot, isolated: false }));
  const base = await serve(gateway({ profile }));
  const direct = await serve(gateway({ profile, social: socialHandler(socialRoot, true), origins: origin }));
  const get = async (path, expected = 200, method = 'GET', url = base) => {
    const response = await fetch(url + path, { method, headers: { origin } });
    assert.equal(response.status, expected, path);
    if (expected !== 404) {
      assert.match(response.headers.get('cache-control'), /no-store/);
      assert.match(response.headers.get('x-robots-tag'), /noindex/);
    }
    if (expected === 200) assert.equal(response.headers.get('access-control-allow-origin'), origin);
    const body = await response.text();
    assert.doesNotMatch(body, /sensitive|evidence|private|authorized|position|approval|trace|objects/);
    if (method === 'HEAD') assert.equal(body, '');
    return body && JSON.parse(body);
  };
  await get(status, 503, 'GET', production);
  const summary = await get(status);
  assert.deepEqual(await get(status, 200, 'GET', direct), summary);
  assert.equal((await fetch(direct + status, { headers: { origin: origin + '.invalid' } }))
    .headers.get('access-control-allow-origin'), null);
  assert.equal((await get(school + 'social', 200, 'GET', direct)).expires_at, '2099-12-31T00:00:00Z');
  assert.equal(summary.schools_verified, 2);
  assert.equal(summary.search_used, 0);
  assert.equal(summary.search_limit, null);
  assert.equal(summary.series_count, 1);
  await get(status, 200, 'HEAD');
  await get(status, 405, 'POST');
  await get(status + '?x=1', 400);
  await get(school + 'videos?release=old', 400);
  await get(school + 'social', 405, 'PUT', profile);
  await get(school + 'video-series/PL%2Fexample', 404);
  const { accounts } = await get(school + 'social');
  assert.deepEqual(Object.keys(accounts[0]).sort(), ['account_id', 'name', 'platform', 'url']);
  const { items } = await get(school + 'videos');
  assert.deepEqual(items.map(i => i.kind), ['series', 'single']);
  assert.equal(items[0].episode_count, 2);
  assert.equal(items[0].published_at, '2025-01-03T00:00:00Z');
  assert.equal(items[0].thumbnail_url, 'https://wsrv.nl/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg');
  assert.equal(items[1].thumbnail_url, 'https://wsrv.nl/?url=https://i.ytimg.com/vi/ggggggggggg/hqdefault.jpg');
  const detail = school + 'video-series/yt:PL_example';
  const { episodes } = await get(detail);
  assert.deepEqual(episodes.map(i => i.id), ['aaaaaaaaaaa', 'bbbbbbbbbbb']);
  assert.equal(episodes[1].embeddable, false);
  const originalFetch = globalThis.fetch;
  try {
    globalThis.fetch = (url, init) => {
      assert.equal(url, 'https://api.unirank.net' + detail);
      return originalFetch(base + detail, init);
    };
    let response;
    await readPreviewApi({ url: detail, method: 'GET', headers: {} }, {
      writeHead(code) {
        assert.equal(code, 200);
        return { end(body) { response = JSON.parse(body); } };
      },
    }, assert.fail);
    for (const locale of ['zh', 'en', 'ja']) {
      assert.equal(parseAccounts({ qid: 'Q1', accounts }, 'Q1').length, 1);
      const [group] = videos({ qid: 'Q1', items }, 'Q1', locale, base, accounts);
      const list = videos(response, 'Q1', locale, base, accounts, group);
      assert.equal(group.count, 2);
      assert.deepEqual(list.map(v => v.id), episodes.map(v => v.id));
      assert.equal(list[1].player, undefined);
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
  await get(detail.replace('Q1', 'Q2'), 404);
  const clock = Date.now;
  Date.now = () => Date.parse('2099-06-01T00:00:00Z');
  assert.equal((await get(school + 'social')).accounts.length, 1);
  assert.deepEqual((await get(school + 'videos')).items, []);
  await get(detail, 404);
  Date.now = () => Date.parse('2100-01-01T00:00:00Z');
  assert.deepEqual((await get(school + 'social')).accounts, []);
  Date.now = clock;
  await promisify(execFile)(process.env.SOCIAL_TEST_PYTHON, ['-m', 'backend.social_media.release',
    exchange, 'install', root, second, first]);
  assert.deepEqual((await get(school + 'social')).accounts, []);
  assert.deepEqual((await get(school + 'videos')).items, []);
  await get(detail, 404);
  assert.equal((await get(status)).schools_verified, 1);
} finally {
  for (const server of servers) server.close();
}
