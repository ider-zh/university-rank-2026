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
const { loadNews, appendPage, NewsList, relativeDay, default: SchoolNews } = module.exports;

const id = 'Q49108';
const item = {
  title: 'Engineering & <science>', source: 'Campus News', sourceType: 'official',
  url: 'https://example.org/article', language: 'en', publishedAt: '2026-11-01T23:55:00Z',
};
const feed = { schemaVersion: 1, entityId: id, updatedAt: '2026-11-12T00:00:00.000Z', items: [item] };
const render = (items, locale) => renderToStaticMarkup(createElement(NewsList, { items, locale }));
const request = async (qid = id, signal = new AbortController().signal) =>
  (await loadNews(qid, 'https://api.example.org/', signal))?.items ?? [];

test('only the eight newest stories render, and complete feeds do not request older pages', async t => {
  const items = Array.from({ length: 20 }, (_, n) => ({ ...item, url: item.url + n }));
  const loadPage = t.mock.fn();
  for (const locale of ['zh', 'en', 'ja']) {
    const html = nextCursor => renderToStaticMarkup(createElement(NewsList, { items, locale, nextCursor, loadPage }));
    for (const cursor of [undefined, '', 'opaque']) {
      const rendered = html(cursor);
      assert.equal((rendered.match(/<time /g) || []).length, 8);
      assert.doesNotMatch(rendered, /<button|opaque/);
    }
  }
  assert.equal(loadPage.mock.callCount(), 0);
});

test('page accumulation keeps the newest eight items and stops pagination at the cap', () => {
  const items = Array.from({ length: 10 }, (_, n) => ({
    ...item, title: 'Story ' + n, url: item.url + n,
    publishedAt: `2026-11-${String(n + 1).padStart(2, '0')}T00:00:00Z`,
  }));
  const first = appendPage({ items: items.slice(0, 5), nextCursor: 'page-2' });
  const latest = appendPage({ items: items.slice(5), nextCursor: 'page-3' }, first);
  assert.deepEqual(latest.items.map(story => story.title), [
    'Story 9', 'Story 8', 'Story 7', 'Story 6', 'Story 5', 'Story 4', 'Story 3', 'Story 2',
  ]);
  assert.equal(latest.nextCursor, undefined);
});

test('older pages encode the opaque cursor, validate school and preserve the original feed on failure', async t => {
  const cursor = ' ?x&=+/%#';
  const first = appendPage({ items: [item], nextCursor: cursor });
  const other = { ...item, url: item.url + '/other' };
  const responses = [new Response(null, { status: 400 }), Response.json({ ...feed, entityId: 'Q13371' }),
    Response.json({ ...feed, items: [item, other, other], nextCursor: 2 })];
  const fetch = t.mock.method(globalThis, 'fetch', async () => responses.shift());
  const more = () => loadNews(id, 'https://api.example.org/', new AbortController().signal, first.nextCursor);
  assert.equal(await more(), null);
  assert.equal(await more(), null);
  const next = appendPage(await more(), first);
  assert.deepEqual(first.items, [item]);
  assert.deepEqual(next.items, [item, other]);
  assert.equal(next.nextCursor, undefined);
  for (const { arguments: [url, options] } of fetch.mock.calls) {
    assert.equal(url, 'https://api.example.org/api/v1/schools/Q49108/news?' + new URLSearchParams({ cursor }));
    assert.equal(options.cache, 'no-store');
    assert.equal(options.credentials, 'omit');
  }
});

test('stop on empty pages, repeated first pages and cursor cycles without replacing earlier articles', () => {
  const first = appendPage({ items: [item], nextCursor: 'a' });
  for (const items of [[], [item], [{ ...item, title: 'Changed' }]]) {
    const page = appendPage({ items, nextCursor: 'b' }, first);
    assert.deepEqual(page.items, [item]);
    assert.equal(page.nextCursor, undefined);
  }
  const second = appendPage({ items: [{ ...item, url: item.url + '2' }], nextCursor: 'b' }, first);
  assert.equal(second.nextCursor, 'b');
  for (const nextCursor of ['a', 'b']) {
    const last = appendPage({ items: [{ ...item, url: item.url + '3' }], nextCursor }, second);
    assert.equal(last.items.length, 3);
    assert.equal(last.nextCursor, undefined);
  }
});

test('site locale selects the matching translation, retaining the original language and URL', () => {
  const translated = { ...item, translations: {
    zh: { title: '科学新闻', language: 'zh-Hans', source: 'machine' },
    ja: { title: '科学ニュース', language: 'ja', source: 'machine' },
  }};
  assert.match(render([translated], 'zh'), /科学新闻/);
  assert.match(render([translated], 'ja'), /科学ニュース/);
  for (const locale of ['en','zh','ja']) {
    assert.doesNotMatch(render([translated], locale), /机器翻译|機械翻訳|[Mm]achine translat|AI翻译|newapi/);
  }
  assert.doesNotMatch(render([translated], 'en'), /Machine translated|科学/);
  assert.match(render([translated], 'zh'), /example.org\/article.*hrefLang="en"/i);
});

test('news titles and decorative arrows share a balanced line box without changing link text', () => {
  for (const [locale, title] of [
    ['zh', '人工智能时代，做科学家意味着什么？'],
    ['en', 'What does it mean to be a scientist in a world with AI?'],
    ['ja', 'AI時代に科学者であるとはどういうことか'],
  ]) {
    const html = render([{ ...item, title, language: locale }], locale);
    assert.match(html, /<a href="https:\/\/example\.org\/article"/);
    assert.match(html, /<span [^>]*dir="auto" class="[^"]*\btext-balance\b[^"]*">/);
    assert.ok(html.includes('>' + title + ' <span aria-hidden="true"'));
    assert.ok(html.includes('>↗</span></span>'));
  }
});

test('local dates cross calendar boundaries, including daylight saving, in each language', () => {
  const previous = process.env.TZ;
  try {
    process.env.TZ = 'Asia/Shanghai';
    const published = '2026-03-08T15:59:59Z';
    for (const [locale, today, one, two] of [['zh','今天','1 天前','2 天前'],
      ['ja','今日','1日前','2日前'],['en','Today','1 day ago','2 days ago']]) {
      assert.equal(relativeDay(published, locale, Date.parse(published)), today);
      assert.equal(relativeDay(published, locale, Date.parse('2026-03-08T16:00:00Z')), one);
      assert.equal(relativeDay(published, locale, Date.parse('2026-03-09T16:00:00Z')), two);
    }
    process.env.TZ = 'America/New_York';
    assert.equal(relativeDay(published, 'en', Date.parse('2026-03-08T16:00:00Z')), 'Today');
    assert.equal(relativeDay('2026-03-08T04:59:59Z','en',Date.parse('2026-03-09T04:00:00Z')), '2 days ago');
    assert.equal(relativeDay('2026-03-08T16:01:00Z','en',Date.parse(published)), '');
    assert.equal(relativeDay('invalid','en',Date.parse(published)), '');
  } finally {
    if (previous) process.env.TZ = previous; else delete process.env.TZ;
  }
});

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

test('unsafe links and malformed entries are removed and all valid articles are sorted newest first', async t => {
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
  assert.deepEqual((await request()).map(entry => entry.title), ['6', '5', '4', '3', '2', '1']);
});

test('fallback keeps original text, exact timestamp, local date, language and safe link', () => {
  const items = [
    { ...item, review: 'unrequested' },
    { ...item, url: 'https://example.org/media', sourceType: 'media', language: 'zh-Hans-x-news', title: '校园报道' },
  ];
  const en = render(items, 'en');
  const zh = render(items, 'zh');
  assert.match(en, /Latest news.*Simplified Chinese/);
  assert.match(zh, /最新新闻.*英语/);
  const date = new Intl.DateTimeFormat('en',{ year:'numeric',month:'long',day:'numeric' });
  assert.ok(en.includes(date.format(new Date(item.publishedAt))));
  for (const html of [en, zh]) {
    assert.match(html, /id="news"/);
    assert.match(html, /href="https:\/\/example.org\/article" target="_blank" rel="noopener noreferrer"/);
    assert.match(html, /lang="en".*Engineering &amp; &lt;science&gt;.*2026-11-01T23:55:00Z.*lang="zh-Hans-x-news".*校园报道/);
    assert.doesNotMatch(html, /unrequested/);
  }
});

test('summaries use the site locale, preserve bylines, and leave no placeholders for missing text', () => {
  const article = { ...item, author: 'First Last', summary: 'Campus announcement', summaryTranslations: {
    zh: {language:'zh-Hans',summary:'校园公告'}, ja: {language:'ja',summary:'キャンパスのお知らせ'},
  }};
  for (const [locale, phrase] of [['en','Campus announcement'],['ja','キャンパスのお知らせ'],['zh','校园公告']]) {
    const html = render([article],locale);
    assert.ok(html.includes(phrase));
    assert.match(html,/data-news-summary.*<time .*shrink-0.*data-news-author.*First Last/);
    assert.doesNotMatch(html,/line-clamp|truncate/);
    assert.doesNotMatch(render([item],locale),/data-news-author|data-news-summary/);
  }
  assert.doesNotMatch(render([{...article,summaryTranslations:null}], 'zh'), /data-news-summary/);
  assert.doesNotMatch(render([{...article,summary:undefined}], 'ja'), /data-news-summary/);
});

test('the first eight stay in order with summaries and bylines', () => {
  const rows = Array.from({length: 10}, (_, i) => ({
    ...item, title: 'Headline ' + i, url: item.url + i,
    source: 'Publisher ' + i, author: 'Writer ' + i, summary: 'Summary ' + i,
  }));
  for (const count of [1, 2, 5, 8, 10]) {
    const html = render(rows.slice(0, count), 'en');
    assert.equal((html.match(/<time /g) || []).length, Math.min(count,8));
    assert.deepEqual(html.match(/Headline [0-9]/g), rows.slice(0, Math.min(count,8)).map(row => row.title));
    assert.deepEqual(html.match(/Summary [0-9]/g), rows.slice(0, Math.min(count,8)).map(row => row.summary));
    assert.match(html, /Writer 0/);
    assert.match(html, /Publisher 0/);
  }
  assert.doesNotMatch(render([{...rows[0], summary: undefined}], 'en'), /data-news-summary/);
});
