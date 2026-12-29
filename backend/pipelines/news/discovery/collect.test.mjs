import test from 'node:test';
import assert from 'node:assert/strict';
import { collectNews, identity, selectItems } from './collect.mjs';
import { parseFeed, parseList, sources, futurity } from './sources.mjs';

process.env.NEWS_STATE_DB = ':memory:';

const now = Date.parse('2026-12-18T06:00:00Z');
const mit = sources.get('Q49108');
const yale = 'Q49112';
const article = 'https://www.futurity.org/research-3346153/';

test('Stanford and Oxford accept department news but not vacancies or external links', async () => {
  const rows = [
    { title: 'Research', guid: 'CS oucl-Research-news-42', url: 'http://www.cs.ox.ac.uk/news/42-full.html' },
    { title: 'Job', guid: 'CS oucl-Vacancies-Research-41', url: 'http://www.cs.ox.ac.uk/news/41-full.html' },
    { title: 'External', guid: 'CS oucl-Awards-40', url: 'http://evil.org/news/40-full.html' },
  ];
  const oxford = selectItems(rows.map(row => ({ ...row, date: '2026-12-14' })), sources.get('Q34433'), now);
  assert.deepEqual(oxford.map(item => item.url), ['https://www.cs.ox.ac.uk/news/42-full.html']);
  const stanford = await collectNews('Q41506', { now, load: async () =>
    '<rss><channel><item><title>Research</title><link>/news/test</link><pubDate>2026-12-17</pubDate></item></channel></rss>' });
  assert.equal(stanford[0].url, 'https://engineering.stanford.edu/news/test');
});

function searchCard(label, url = article) {
  return `<div class="category-post"><a href="${url}">Headline</a>
    <span class="title-secondary"><a href="/university/x/">${label}</a></span></div>`;
}

function story(label, host, date = '2026-12-15T01:02:03+00:00') {
  return `<meta property="article:published_time" content="${date}" />
    <h1>Research &amp; <em>discovery</em></h1>
    <a href="https://www.futurity.org/university/x/" rel="tag">${label}</a>
    <p>Source: <a href="https://${host}/news/">Lab</a></p>`;
}

test('RSS uses published time with offset and only requested metadata', async () => {
  const calls = [];
  const load = async url => {
    calls.push(url);
    return `<rss><channel><item><title> A &amp; B </title><link>https://news.mit.edu/2026/a</link>
      <description>Not for display</description><pubDate>Thu, 17 Dec 2026 16:55:00 -0500</pubDate>
      <media:title>Not the headline</media:title></item></channel></rss>`;
  };
  assert.deepEqual(await collectNews('Q49108', { now, load }), [{
    title: 'A & B', url: 'https://news.mit.edu/2026/a', publishedAt: '2026-12-17T21:55:00.000Z',
    language: 'en', source: 'MIT News', sourceType: 'official',
  }]);
  assert.deepEqual(calls, [mit.feed]);
});

test('Atom uses alternate link and original published date, not updated', () => {
  const rows = parseFeed(`<feed><entry><title><![CDATA[One]]></title><link rel="self" href="https://example.org/"/>
    <link href="https://news.mit.edu/2026/one"/><updated>2026-12-17T09:00:00Z</updated>
    <published>2026-12-01T09:00:00Z</published></entry></feed>`);
  assert.equal(selectItems(rows, mit, now)[0].publishedAt, '2026-12-01T09:00:00.000Z');
  assert.throws(() => parseFeed('<!DOCTYPE rss><rss/>'));
});

test('rejects invalid dates, stale posts, future dates and links outside the newsroom', () => {
  const invalid = ['2026-11-31', '2026-11-18T05:59:59Z', '2026-12-18T06:00:01Z', '2026-12-01T12:00:00', '']
    .map(date => ({ date, title: 'Test', url: '/2026/article' }));
  for (const url of ['javascript:alert(1)', 'https://news.mit.edu.evil.test/2026/a',
    'http://news.mit.edu/2026/a', 'https://user@news.mit.edu/2026/a', 'https://news.mit.edu:8080/2026/a',
    'https://news.mit.edu/redirect?url=evil', '//other.example/2026/x', '']) {
    invalid.push({ date: '2026-12-15', title: 'Test', url });
  }
  assert.deepEqual(selectItems(invalid, mit, now), []);
});

test('sorts before deduplication by title and URL and takes five', () => {
  const rows = Array.from({ length: 8 }, (_, i) =>
    ({ title: 'News ' + i, url: '/2026/' + i, date: '2026-12-0' + (i + 1) }));
  rows.push({ title: ' NEWS   7 ', url: '/2026/new', date: '2026-12-09' });
  rows.push({ title: 'Another', url: '/2026/6?utm_source=x#section', date: '2026-12-10' });
  assert.deepEqual(selectItems(rows, mit, now).map(n => n.title),
    ['Another', 'NEWS 7', 'News 5', 'News 4', 'News 3']);
});

test('failed, malformed, empty and stale feeds fall through to the official HTML list', async () => {
  for (const xml of [null, '<rss>', '<rss/>', `<rss><channel><item><title>Old</title>
      <link>https://news.mit.edu/2026/old</link><pubDate>2026-10-10</pubDate></item></channel></rss>`]) {
    const calls = [];
    const items = await collectNews('Q49108', { now, load: async url => {
      calls.push(url);
      if (url === mit.feed) {
        if (!xml) throw new Error('timeout');
        return xml;
      }
      return `<article><a class="term-page--news-article--item--title--link" href="/2026/list">List</a>
        <time datetime="2026-12-11T00:00:00Z"></time></article>`;
    } });
    assert.deepEqual(calls, [mit.feed, mit.list]);
    assert.equal(items[0].title, 'List');
  }
});

test('HTML-only newsroom keeps source calendar day and resolves relative URLs', () => {
  const tsinghua = sources.get('Q16955');
  const rows = parseList(`<a href="../info/123/456.htm"><div class="sj"><p>17</p><span>2026.12</span></div>
    <p class="bt">中文标题</p></a>`, tsinghua);
  assert.deepEqual(selectItems(rows, tsinghua, now), [{
    title: '中文标题', source: '清华新闻网', language: 'zh-Hans', sourceType: 'official',
    url: 'https://www.tsinghua.edu.cn/info/123/456.htm', publishedAt: '2026-12-17T00:00:00.000Z',
  }]);
});

test('unconfigured QID searches by full name and validates publisher, attribution and time', async () => {
  assert.equal(sources.has(yale), false);
  const calls = [];
  const items = await collectNews(yale, { now, load: async url => {
    calls.push(url);
    if (url === article) return story('Yale University', 'medicine.yale.edu');
    return searchCard('Yale University') + searchCard('Yale University', article + '?tracking')
      + searchCard('Yale University', 'https://attacker.example/story-123/') + searchCard('YU');
  } });
  assert.deepEqual(calls, ['https://www.futurity.org/?s=Yale+University', article]);
  assert.deepEqual(items, [{
    title: 'Research & discovery', url: article, source: 'Futurity', sourceType: 'media',
    publishedAt: '2026-12-15T01:02:03.000Z', language: 'en',
  }]);
});

test('homonyms in Germany and the US require distinct institutional credits', async () => {
  const label = 'Heidelberg University';
  for (const [qid, host, count] of [['Q151510', 'www.uni-heidelberg.de', 1], ['Q5698693', 'www.uni-heidelberg.de', 0],
    ['Q151510', 'heidelberg.edu', 0], ['Q5698693', 'heidelberg.edu', 1], ['Q5698693', 'heidelberg.edu.evil.org', 0]]) {
    const items = await collectNews(qid, { now, load: async url =>
      url === article ? story(label, host) : searchCard(label) });
    assert.equal(items.length, count);
  }
  assert.equal(identity('Q34433').matches('Oxford University'), true);
  assert.equal(identity('Q49108').matches('MIT'), false);
  assert.equal(identity('Q219563').matches('Washington University in St. Louis'), false);
});

test('even a configured school reaches media after official failures, and declines stale or ambiguous credits', async () => {
  for (const [label, host, date, count] of [
    ['Harvard University', 'harvard.edu', '2026-12-12', 1],
    ['Harvard University', 'harvard.edu', '2026-10-12', 0],
    ['Harvard University', 'stanford.edu', '2026-12-12', 0],
    ['HU', 'harvard.edu', '2026-12-12', 0],
  ]) {
    const calls = [];
    const items = await collectNews('Q13371', { now, load: async url => {
      calls.push(url);
      if (!url.startsWith(futurity.list)) throw new Error('blocked');
      return url === article ? story(label, host, date) : searchCard('Harvard University');
    } });
    assert.equal(calls.length, count ? 6 : 7);
    assert.deepEqual(calls.slice(2,4), ['https://hms.harvard.edu/news/search','https://hsph.harvard.edu/feed/']);
    assert.equal(items.length, count);
  }
});

test('unknown IDs never trigger requests and total failure returns no replacements', async () => {
  let count = 0;
  const load = async () => { count++; throw new Error('offline'); };
  assert.deepEqual(await collectNews('../Q49108', { load }), []);
  assert.equal(count, 0);
  assert.deepEqual(await collectNews('Q13371', { load }), []);
  assert.equal(count, 6);
});
