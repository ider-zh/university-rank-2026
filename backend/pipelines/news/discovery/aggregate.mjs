import { decodeHTML } from 'entities';
import { normalize } from './catalog.mjs';
import { timestamp } from './items.mjs';
import { safeURL } from './network.mjs';
import { parseFeed } from './sources.mjs';

export const AGGREGATE_VERSION = 'aggregate-v1';
const DAY_MS = 86400_000;
const TRACKING_PARAM = /^(?:utm_[^=]+|fbclid|gclid|yclid|mc_[^=]+|ref|ref_src|ref_url)$/i;
const NEWS_SEGMENT = /^(?:news|newsroom|press|media|stories|actualit[eé]s|noticias?|not[ií]cias?|aktuelles|nachrichten|press-releases?|bulletin|gazette)$/i;

const LANGUAGE_EDITION = new Map([
  ['en', { hl: 'en-US', gl: 'US', ceid: 'US:en' }],
  ['zh-Hans', { hl: 'zh-CN', gl: 'CN', ceid: 'CN:zh-Hans' }],
  ['zh-Hant', { hl: 'zh-TW', gl: 'TW', ceid: 'TW:zh-Hant' }],
  ['ja', { hl: 'ja', gl: 'JP', ceid: 'JP:ja' }],
  ['fr', { hl: 'fr', gl: 'FR', ceid: 'FR:fr' }],
  ['de', { hl: 'de', gl: 'DE', ceid: 'DE:de' }],
  ['es', { hl: 'es', gl: 'ES', ceid: 'ES:es' }],
  ['pt-BR', { hl: 'pt-BR', gl: 'BR', ceid: 'BR:pt-419' }],
]);

function cleanText(value) {
  return decodeHTML(String(value ?? '')).replace(/<!\[CDATA\[|\]\]>/g, '').replace(/\s+/g, ' ').trim();
}

function languageOf(school, language) {
  const wanted = language || school?.language || 'en';
  if (wanted === 'zh') return 'zh-Hans';
  try {
    return Intl.getCanonicalLocales(wanted)[0] || 'en';
  } catch {
    return 'en';
  }
}

export function editionFor(school, language) {
  const locale = languageOf(school, language);
  const base = LANGUAGE_EDITION.get(locale) || LANGUAGE_EDITION.get(locale.split('-')[0]);
  if (base) return base;
  const country = /^[A-Z]{2}$/.test(school?.country || '') ? school.country : 'US';
  const short = locale.split('-')[0];
  return { hl: locale, gl: country, ceid: `${country}:${short}` };
}

export function googleNewsQuery(school, { site, days = 7, department } = {}) {
  const phrase = department?.query || school.query;
  const parts = [`"${phrase.replace(/"/g, '')}"`];
  const domain = site || department?.host || school.host;
  if (domain) parts.push(`site:${domain.replace(/^www\./, '')}`);
  if (Number.isInteger(days) && days > 0) parts.push(`when:${days}d`);
  return parts.join(' ');
}

export function googleNewsRSSURL(school, options = {}) {
  const edition = editionFor(school, options.language);
  const url = new URL('https://news.google.com/rss/search');
  url.searchParams.set('q', googleNewsQuery(school, options));
  url.searchParams.set('hl', options.hl || edition.hl);
  url.searchParams.set('gl', options.gl || edition.gl);
  url.searchParams.set('ceid', options.ceid || edition.ceid);
  return url.href;
}

export function gdeltQuery(school, options = {}) {
  const { domain, language, timespan = '7d', department, maxRecords = 100 } = options;
  const phrase = `"${(department?.query || school.query).replace(/"/g, '')}"`;
  const parts = [phrase];
  const host = domain || department?.host || school.host;
  if (host) parts.push(`domain:${host.replace(/^www\./, '')}`);
  const lang = languageOf(school, language).split('-')[0];
  if (lang && lang !== 'en') parts.push(`sourcelang:${lang}`);
  const query = parts.join(' ');
  const url = new URL('https://api.gdeltproject.org/api/v2/doc/doc');
  url.searchParams.set('query', query);
  url.searchParams.set('mode', 'artlist');
  url.searchParams.set('maxrecords', String(maxRecords));
  url.searchParams.set('format', 'json');
  url.searchParams.set('timespan', timespan);
  return { query, url: url.href };
}

function sourceBlocks(xml) {
  return String(xml).match(/<item\b[\s\S]*?<\/item>/gi) ?? [];
}

export function parseGoogleNews(xml, school, { now = Date.now(), maxAgeMs = 30 * DAY_MS, preserveSlash = false } = {}) {
  const rows = parseFeed(xml);
  const blocks = sourceBlocks(xml);
  return rows.flatMap((row, index) => {
    const url = canonicalURL(row.url, undefined, preserveSlash);
    const publishedAt = timestamp(row.date);
    if (!url || !Number.isFinite(publishedAt) || publishedAt > now || now - publishedAt > maxAgeMs) return [];
    const sourceTag = /<source\b[^>]*\burl="([^"]*)"[^>]*>([\s\S]*?)<\/source>/i.exec(blocks[index] || '');
    const publisher = cleanText(sourceTag?.[2]) || publisherFromTitle(row.title);
    const publisherURL = safeURL(cleanText(sourceTag?.[1]));
    return [{
      title: cleanText(row.title),
      url,
      publishedAt: new Date(publishedAt).toISOString(),
      publisher,
      publisherDomain: publisherURL?.hostname.replace(/^www\./, '') || '',
      provider: 'google_news',
      language: languageOf(school),
      aggregatorHost: 'news.google.com',
    }];
  });
}

export function parseGDELT(json, school, { now = Date.now(), maxAgeMs = 30 * DAY_MS, preserveSlash = false } = {}) {
  const data = typeof json === 'string' ? JSON.parse(json) : json;
  if (!data || !Array.isArray(data.articles)) return [];
  return data.articles.flatMap(article => {
    const url = canonicalURL(article.url, undefined, preserveSlash);
    const match = /^(\d{4})(\d{2})(\d{2})T?(\d{2})(\d{2})(\d{2})Z$/.exec(article.seendate || '');
    const publishedAt = match ? Date.parse(`${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:${match[6]}Z`) : NaN;
    if (!url || !Number.isFinite(publishedAt) || publishedAt > now || now - publishedAt > maxAgeMs) return [];
    return [{
      title: cleanText(article.title),
      url,
      publishedAt: new Date(publishedAt).toISOString(),
      publisher: cleanText(article.domain) || 'GDELT',
      publisherDomain: cleanText(article.domain).toLowerCase(),
      provider: 'gdelt',
      language: languageOf(school, article.language),
      aggregatorHost: 'api.gdeltproject.org',
    }];
  });
}

export function publisherFromTitle(title) {
  const value = cleanText(title);
  const parts = value.split(/\s+[-–—|]\s+/);
  if (parts.length < 2) return '';
  const tail = parts.at(-1);
  return tail.length <= 80 && !/[.!?。！？]$/.test(tail) ? tail : '';
}

export function canonicalURL(value, base, preserveSlash = false) {
  const url = safeURL(value, base);
  if (!url) return;
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (TRACKING_PARAM.test(key)) url.searchParams.delete(key);
  }
  let href = url.href;
  if (!preserveSlash && href.endsWith('/') && url.pathname !== '/') href = href.slice(0, -1);
  return href;
}

export function titleDedupeKey(title, publisher) {
  let value = cleanText(title);
  const pub = cleanText(publisher);
  if (pub) {
    const suffix = new RegExp(`\\s+[-–—|]\\s+${pub.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`, 'i');
    value = value.replace(suffix, '');
  }
  return normalize(value).replace(/\s+/g, ' ').trim();
}

function titleDayKey(article) {
  return `${article.publishedAt.slice(0, 10)}:${titleDedupeKey(article.title, article.publisher)}`;
}

export function classifyArticle(article, school, canonical = article.url) {
  let url;
  try { url = new URL(canonical); } catch { url = undefined; }
  const officialDomain = !!url && school.owns(url.href);
  const publisherIsSchool = !!article.publisherDomain
    && school.owns(`https://${article.publisherDomain}`);
  const unresolvedRedirect = url?.hostname.replace(/^www\./, '') === 'news.google.com';
  return {
    sourceType: officialDomain || publisherIsSchool ? 'official' : 'media',
    attribution: officialDomain ? 'canonical_school_domain'
      : publisherIsSchool ? 'publisher_school_domain'
        : unresolvedRedirect ? 'aggregator_redirect_unresolved' : 'external_publisher',
    canonicalURL: canonical,
    publisher: article.publisher || article.provider,
    provider: article.provider,
  };
}

function rankScore(article, classification) {
  let score = 50;
  if (classification.sourceType === 'official') score -= 30;
  if (classification.attribution === 'canonical_school_domain') score -= 12;
  if (article.provider === 'official_feed' || article.provider === 'department_feed') score -= 12;
  if (article.provider === 'google_news') score += 4;
  if (article.provider === 'gdelt') score += 8;
  if (article.repost) score += 10;
  if (article.canonicalUnresolved) score += 20;
  return score;
}

function storeItem(article, classification) {
  const source = [classification.publisher, article.department].filter(Boolean).join(' / ').slice(0, 256)
    || article.provider;
  return {
    title: cleanText(article.title).slice(0, 1024),
    url: classification.canonicalURL.slice(0, 4096),
    publishedAt: article.publishedAt,
    source,
    language: article.language || 'en',
    sourceType: classification.sourceType,
  };
}

/**
 * Merge articles from official, department and aggregator providers.
 * The same canonical URL or same title/calendar-day cluster is counted once.
 * External coverage is retained as media but is never promoted to an official feed.
 */
export function dedupeArticles(articles, school) {
  const groups = [];
  let duplicates = 0;
  for (const raw of articles ?? []) {
    if (!raw?.title || !raw?.url || !raw?.publishedAt) { duplicates++; continue; }
    const canonical = canonicalURL(raw.url) || raw.url;
    const article = { ...raw, url: canonical };
    const classification = classifyArticle(article, school, canonical);
    const urlKey = canonical.startsWith('https://news.google.com/') ? `redirect:${canonical}` : `url:${canonical}`;
    const titleKey = `title:${titleDayKey(article)}`;
    let group = groups.find(g => g.keys.has(urlKey) || g.keys.has(titleKey));
    if (!group) {
      group = { keys: new Set(), members: [], classifications: [] };
      groups.push(group);
    } else {
      duplicates++;
    }
    group.keys.add(urlKey);
    group.keys.add(titleKey);
    group.members.push(article);
    group.classifications.push(classification);
  }
  const accepted = [];
  const evidence = [];
  for (const group of groups) {
    let winner = 0;
    let best = Infinity;
    group.members.forEach((article, index) => {
      const score = rankScore(article, group.classifications[index]);
      if (score < best) { best = score; winner = index; }
    });
    const article = group.members[winner];
    const classification = group.classifications[winner];
    const urls = [...new Set(group.members.map(m => m.url))];
    const item = storeItem(article, classification);
    accepted.push(item);
    evidence.push({
      ...item,
      attribution: classification.attribution,
      provider: article.provider,
      publisherDomain: article.publisherDomain || null,
      duplicateURLs: urls.slice(0, 8),
      duplicateCount: group.members.length - 1,
      canonicalUnresolved: classification.attribution === 'aggregator_redirect_unresolved',
    });
  }
  accepted.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
  return { items: accepted.slice(0, 50), evidence, duplicates };
}

/** Derive an unverified department news index from an official article URL. */
export function departmentCandidate(url, school, { known = [] } = {}) {
  const canonical = canonicalURL(url);
  if (!canonical || !school.owns(canonical)) return null;
  const u = new URL(canonical);
  const segments = u.pathname.split('/').filter(Boolean);
  if (!segments.length || /\d{4}/.test(u.pathname)) {
    const newsIndex = segments.findIndex(segment => NEWS_SEGMENT.test(segment));
    if (newsIndex < 0) return null;
    var prefix = segments.slice(0, newsIndex + 1);
  } else {
    const newsIndex = segments.findIndex(segment => NEWS_SEGMENT.test(segment));
    if (newsIndex >= 0) prefix = segments.slice(0, newsIndex + 1);
    else if (/^[a-z]{2,16}$/i.test(segments[0]) && segments.length > 1) prefix = [segments[0]];
    else return null;
  }
  if (!prefix?.length) return null;
  const candidate = new URL(u.origin + '/' + prefix.join('/') + '/').href;
  if (candidate === school.website || known.some(existing => {
    const value = canonicalURL(existing);
    return value && (value === candidate || value === candidate.slice(0, -1));
  })) return null;
  return {
    qid: school.id,
    url: candidate,
    kind: 'list',
    label: prefix.join(' / '),
    from: canonical,
    status: 'unverified',
    source: 'aggregate_official_article',
  };
}

export function aggregateMetrics(evidence = []) {
  const byAttribution = {};
  const byProvider = {};
  let unresolved = 0;
  for (const row of evidence) {
    byAttribution[row.attribution] = (byAttribution[row.attribution] || 0) + 1;
    byProvider[row.provider] = (byProvider[row.provider] || 0) + 1;
    if (row.canonicalUnresolved) unresolved++;
  }
  return { accepted: evidence.length, unresolved, byAttribution, byProvider };
}
