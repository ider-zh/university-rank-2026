import test from 'node:test';
import assert from 'node:assert/strict';
import {
  googleNewsRSSURL, gdeltQuery, parseGoogleNews, parseGDELT,
  dedupeArticles, canonicalURL, titleDedupeKey, departmentCandidate,
} from './aggregate.mjs';
import { identity } from './catalog.mjs';

const now = Date.parse('2026-12-23T08:00:00Z');
const harvard = identity('Q13371');

test('builds low-frequency school and department queries with edition parameters', () => {
  const url = new URL(googleNewsRSSURL(harvard, { days: 7 }));
  assert.match(url.searchParams.get('q'), /^"Harvard University" site:harvard\.edu when:7d$/);
  assert.equal(url.searchParams.get('hl'), 'en-US');
  assert.equal(url.searchParams.get('ceid'), 'US:en');
  const gdelt = gdeltQuery(harvard);
  assert.match(gdelt.query, /domain:harvard\.edu/);
  assert.match(gdelt.url, /mode=artlist/);
});

test('parses Google News source, date and tracking-normalized link', () => {
  const xml = `<rss><channel><item>
    <title>New lab opens - Harvard Gazette</title>
    <link>https://news.google.com/rss/articles/abc?utm_source=x</link>
    <pubDate>Tue, 23 Dec 2026 01:00:00 GMT</pubDate>
    <source url="https://news.harvard.edu/">Harvard Gazette</source>
  </item></channel></rss>`;
  const rows = parseGoogleNews(xml, harvard, { now });
  assert.equal(rows.length, 1);
  assert.equal(rows[0].publisher, 'Harvard Gazette');
  assert.equal(rows[0].provider, 'google_news');
  assert.equal(rows[0].publishedAt, '2026-12-23T01:00:00.000Z');
});

test('parses GDELT seendate and domain metadata', () => {
  const rows = parseGDELT({ articles: [{
    title: 'Story', url: 'https://www.thecrimson.com/a?fbclid=x',
    seendate: '20261223010203Z', domain: 'thecrimson.com', language: 'English',
  }] }, harvard, { now });
  assert.equal(rows[0].url, 'https://www.thecrimson.com/a');
  assert.equal(rows[0].publishedAt, '2026-12-23T01:02:03.000Z');
  assert.equal(rows[0].provider, 'gdelt');
});

test('official canonical article wins over an unresolved aggregator copy', () => {
  const result = dedupeArticles([
    {
      title: 'New lab opens - Harvard Gazette',
      url: 'https://news.google.com/rss/articles/abc',
      publishedAt: '2026-12-23T01:00:00.000Z', publisher: 'Harvard Gazette', provider: 'google_news',
    },
    {
      title: 'New lab opens',
      url: 'https://news.harvard.edu/gazette/story/2026/12/new-lab/',
      publishedAt: '2026-12-23T01:00:00.000Z', publisher: 'Harvard Gazette', provider: 'official_parallel',
      sourceType: 'official',
    },
  ], harvard);
  assert.equal(result.items.length, 1);
  assert.equal(result.items[0].url, 'https://news.harvard.edu/gazette/story/2026/12/new-lab');
  assert.equal(result.items[0].sourceType, 'official');
  assert.equal(result.duplicates, 1);
  assert.equal(result.evidence[0].attribution, 'canonical_school_domain');
});

test('external coverage is retained as media and is not promoted to official', () => {
  const result = dedupeArticles([{
    title: 'Harvard announces partnership',
    url: 'https://www.reuters.com/world/us/harvard-partnership-2026-12-23/',
    publishedAt: '2026-12-23T02:00:00.000Z', publisher: 'Reuters', provider: 'gdelt',
  }], harvard);
  assert.equal(result.items[0].sourceType, 'media');
  assert.equal(result.evidence[0].attribution, 'external_publisher');
});

test('derives an unverified department news index from an official article', () => {
  const candidate = departmentCandidate(
    'https://seas.harvard.edu/news/reactions-action?utm_campaign=x',
    harvard,
  );
  assert.equal(candidate.url, 'https://seas.harvard.edu/news/');
  assert.equal(candidate.status, 'unverified');
  assert.equal(candidate.source, 'aggregate_official_article');
  assert.equal(candidate.qid, 'Q13371');
});

test('canonical and title keys ignore tracking parameters and publisher suffix', () => {
  assert.equal(
    canonicalURL('https://example.org/a?utm_source=x&id=4'),
    'https://example.org/a?id=4',
  );
  assert.equal(
    titleDedupeKey('Research discovery - Harvard Gazette', 'Harvard Gazette'),
    titleDedupeKey('Research discovery'),
  );
});
