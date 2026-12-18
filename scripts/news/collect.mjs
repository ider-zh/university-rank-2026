import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { futurity, parseFeed, parseList, readArticle, searchResults, sources, secondary } from './sources.mjs';

const readJSON = url => JSON.parse(readFileSync(url, 'utf8'));
const { release } = readJSON(new URL('../../src/data/catalog.json', import.meta.url));
const catalog = new URL(`../../public/data/${release}/`, import.meta.url);
const schools = new Map(readJSON(new URL('ranking.json', catalog)).universities.map(u => [u.id, u]));
const maxAge = 30 * 86400_000;
const maxBytes = 3 * 1024 * 1024;
const alternateNames = new Map([
  ['Q34433', ['Oxford University']],
  ['Q35794', ['Cambridge University']],
]);

function clean(value) {
  return typeof value === 'string' ? value.replace(/[\u200B\uFEFF]/g, '').replace(/\s+/g, ' ').trim() : '';
}

function normalize(value) {
  return clean(value).normalize('NFKC').toLowerCase().replace(/[’‘]/g, "'").replace(/[–—]/g, '-');
}

// The query is never an acronym. Require the exact institution label and an independent
// source credit on the catalogued academic domain. Country checks reject homonyms.
export function identity(qid) {
  const school = schools.get(qid);
  if (!school) return;
  const { profiles } = readJSON(new URL(`universities/${qid}.json`, catalog));
  const { en, zh } = school.names;
  const names = [en, zh, profiles.en?.name, profiles.zh?.name, ...(alternateNames.get(qid) ?? [])];
  const aliases = names.map(clean).filter(name =>
    (/\p{L}{2,}.*\s+.*\p{L}{2,}/u.test(name) && !/^[A-Z\s.]+$/.test(name))
    || /[\p{Script=Han}]{4,}/u.test(name)
    || (name === en && /^\p{Lu}\p{Ll}{5,}$/u.test(name)));
  const query = aliases[0];
  const website = profiles.en?.website || profiles.zh?.website;
  if (!query || !URL.canParse(website)) return;
  const host = new URL(website).hostname.replace(/^www\./, '');
  const suffix = host.split('.').at(-1);
  const region = school.countryCode === 'GB' ? 'uk' : school.countryCode?.toLowerCase();
  if (suffix.length === 2 && suffix !== 'eu' && suffix !== region) return;
  const allowed = new Set(aliases.map(normalize));
  return {
    query,
    matches: label => allowed.has(normalize(label)),
    owns(link) {
      if (!URL.canParse(link)) return false;
      const url = new URL(link);
      return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.port
        && (url.hostname === host || url.hostname.endsWith('.' + host));
    },
  };
}

function articleURL(value, profile) {
  const base = new URL(profile.list);
  if (!clean(value) || !URL.canParse(value, base)) return;
  const url = new URL(value, base);
  // Some links from Tsinghua's own list are still absolute HTTP URLs.
  if (url.protocol === 'http:' && profile.upgrade) url.protocol = 'https:';
  if (url.protocol !== 'https:' || url.origin !== base.origin || url.username || url.password
    || !profile.path.test(url.pathname)) return;
  return url.origin + url.pathname;
}

function timestamp(input) {
  let date = clean(input);
  if (/^\d{4}-\d{2}-\d{2}$/.test(date)) date += 'T00:00:00Z';
  const iso = /^(\d{4})-(\d{2})-(\d{2})T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.exec(date);
  const rss = /^(?:[A-Za-z]{3}, )?(\d{1,2}) ([A-Za-z]{3}) (\d{4}) (?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d (?:GMT|UTC|[+-]\d{4})$/.exec(date);
  if (!iso && !rss) return NaN;
  const month = iso ? +iso[2] : 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ').indexOf(rss[2]) + 1;
  const year = iso ? +iso[1] : +rss[3];
  const day = iso ? +iso[3] : +rss[1];
  if (!month || month > 12 || !day || day > new Date(Date.UTC(year, month, 0)).getUTCDate()) return NaN;
  return Date.parse(date);
}

export function selectItems(rows, profile, now) {
  const titles = new Set(), urls = new Set();
  return rows.flatMap(row => {
    const title = clean(row?.title);
    const url = articleURL(row?.url, profile);
    const date = timestamp(row?.date);
    if (!url || url.length > 4096 || !title || title.length > 1024 || /[<>\u0000-\u001f]/.test(title)
      || (profile.accept && !profile.accept(row)) || !Number.isFinite(date)
      || date > now || now - date > maxAge) return [];
    return [{
      title, url, publishedAt: new Date(date).toISOString(), source: profile.name,
      language: profile.language ?? 'en', sourceType: profile === futurity ? 'media' : 'official',
    }];
  }).sort((a, b) => b.publishedAt.localeCompare(a.publishedAt)).filter(item => {
    const key = normalize(item.title);
    const link = item.url.replace(/\/$/, '');
    if (titles.has(key) || urls.has(link)) return false;
    titles.add(key);
    urls.add(link);
    return true;
  }).slice(0, 5);
}

async function download(url) {
  const response = await fetch(url, {
    signal: AbortSignal.timeout(8000), redirect: 'error',
    headers: { 'User-Agent': 'UniversityRankNews/1.0' },
  });
  if (!response.ok) {
    await response.body?.cancel();
    throw new Error(`HTTP ${response.status}`);
  }
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    size += chunk.length;
    if (size > maxBytes) throw new Error('News response too large');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks).toString('utf8');
}

async function mediaSearch(school, load) {
  const search = new URL(futurity.list);
  search.searchParams.set('s', school.query);
  const links = searchResults(await load(search.href), school).map(link => articleURL(link, futurity));
  const candidates = [...new Set(links.filter(Boolean))].slice(0, 6);
  const articles = [];
  // Only fetch validated Futurity permalinks, never the credited university URLs.
  for (let i = 0; i < candidates.length; i += 2) {
    const results = await Promise.allSettled(candidates.slice(i, i + 2).map(async url =>
      readArticle(await load(url), url, school)));
    for (const result of results) if (result.status === 'fulfilled' && result.value) articles.push(result.value);
  }
  return articles;
}

/** Return fresh records only. An empty result must not replace previously stored news. */
export async function collectNews(qid, { load = download, now = Date.now(), onError = () => {} } = {}) {
  if (!schools.has(qid)) return [];
  const steps = [];
  for (const profile of [sources.get(qid), secondary.get(qid)].filter(Boolean)) {
    if (profile.feed) steps.push(['feed', profile, async () => parseFeed(await load(profile.feed))]);
    if (profile.rows) steps.push(['list', profile, async () => parseList(await load(profile.list), profile)]);
  }
  steps.push(['media', futurity, async () => {
    const school = identity(qid);
    return school ? mediaSearch(school, load) : [];
  }]);
  for (const [stage, source, read] of steps) {
    try {
      const items = selectItems(await read(), source, now);
      // A future editorial review step can filter these candidates before persistence.
      if (items.length) return items;
    } catch (error) {
      onError(stage, error);
    }
  }
  return [];
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const qid = process.argv[2];
  if (!schools.has(qid)) throw new Error('Usage: node scripts/news/collect.mjs <catalog QID>');
  const items = await collectNews(qid, { onError: (stage, error) => console.error(stage, error.message) });
  console.log(JSON.stringify(items, null, 2));
}
