import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ts from 'typescript';

const source = readFileSync(new URL('../src/components/SchoolNews.tsx', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const module = { exports: {} };
new Function('require', 'module', 'exports', compiled)(createRequire(import.meta.url), module, module.exports);
const { loadNews, NewsList, default: SchoolNews } = module.exports;

const id = 'Q49108';
const item = {
  title: 'Engineering & <science>', source: 'Campus News', sourceType: 'official',
  url: 'https://example.org/article', language: 'en', publishedAt: '2026-11-01T23:55:00Z',
};
const feed = { schemaVersion: 1, entityId: id, updatedAt: '2026-11-12T00:00:00.000Z', items: [item] };
const render = (items, locale) => renderToStaticMarkup(createElement(NewsList, { items, locale }));
const request = (qid = id, signal = new AbortController().signal) => loadNews(qid, 'https://api.example.org/', signal);

test('school news loads only at runtime, by QID, with no credentials or reused cache', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(feed));
  assert.equal(renderToStaticMarkup(createElement(SchoolNews, { id, locale: 'zh' })), '');
  assert.deepEqual(await request('../Q49108'), []);
  assert.equal(fetch.mock.callCount(), 0);
  assert.deepEqual(await request(), [item]);
  assert.deepEqual(await request('Q13371'), []); // The response still belongs to MIT.
  assert.deepEqual(fetch.mock.calls.map(call => call.arguments[0]), [
    'https://api.example.org/api/v1/schools/Q49108/news',
    'https://api.example.org/api/v1/schools/Q13371/news',
  ]);
  const options = fetch.mock.calls[0].arguments[1];
  assert.equal(options.method ?? 'GET', 'GET');
  assert.equal(options.credentials, 'omit');
  assert.equal(options.mode, 'cors');
  assert.equal(options.cache, 'no-store');
  assert.equal(options.redirect, 'error');
});

test('a late successful response after switching schools is discarded', async t => {
  const controller = new AbortController();
  t.mock.method(globalThis, 'fetch', async () => {
    controller.abort();
    return Response.json(feed);
  });
  assert.deepEqual(await request(id, controller.signal), []);
});

test('invalid or unavailable feeds leave no heading, anchor or empty panel', async t => {
  const replies = [
    () => Response.json({ ...feed, items: [], updatedAt: null }),
    () => Response.json({ ...feed, schemaVersion: 2 }),
    () => Response.json({ ...feed, updatedAt: null }),
    () => Response.json({ ...feed, items: {} }),
    () => new Response('not JSON'),
    () => new Response(null, { status: 503 }),
    () => { throw new TypeError('Failed to fetch'); },
  ];
  t.mock.method(globalThis, 'fetch', async () => replies.shift()());
  while (replies.length) assert.equal(render(await request(), 'zh'), '');
});

test('unsafe links and malformed entries are removed before picking the five newest articles', async t => {
  const invalid = [
    null, { source: ' ' }, { sourceType: 'ad' }, { language: 'bad_tag' }, { title: '' },
    { publishedAt: '2026-02-30T15:00:00Z' }, { publishedAt: '2026-12-01' },
    ...['javascript:alert(1)', 'http://example.org', '//example.org', 'https://user@example.org',
      'https:///bad', 'https://bad\\@example.org', 'https://a b', 'https://'].map(url => ({ url })),
  ].map(fields => fields && { ...item, ...fields });
  const articles = [3, 1, 5, 4, 6, 2].map(day => ({
    ...item, url: item.url + day, title: String(day), publishedAt: '2026-10-0' + day + 'T00:00:00Z',
  }));
  t.mock.method(globalThis, 'fetch', async () => Response.json({ ...feed, items: [...invalid, ...articles] }));
  assert.deepEqual((await request()).map(entry => entry.title), ['6', '5', '4', '3', '2']);
});

test('both languages keep the original text, UTC date, language, provenance and safe link', () => {
  const items = [
    { ...item, summary: 'unrequested', review: 'unrequested' },
    { ...item, url: 'https://example.org/media', sourceType: 'media', language: 'zh-Hans-x-news', title: '校园报道' },
  ];
  const en = render(items, 'en');
  const zh = render(items, 'zh');
  assert.match(en, /Latest news.*Nov 1, 2026.*Official.*English.*Media.*Simplified Chinese/);
  assert.match(zh, /最新新闻.*2026年11月1日.*校方.*英语.*媒体.*中文/);
  for (const html of [en, zh]) {
    assert.match(html, /id="news"/);
    assert.match(html, /href="https:\/\/example.org\/article" target="_blank" rel="noopener noreferrer"/);
    assert.match(html, /lang="en".*Engineering &amp; &lt;science&gt;.*Campus News.*lang="zh-Hans-x-news".*校园报道/);
    assert.doesNotMatch(html, /unrequested/);
  }
});
