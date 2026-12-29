import { parse } from 'ultrahtml';
import { querySelector as one, querySelectorAll as all } from 'ultrahtml/selector';
import { decodeHTML } from 'entities';
import { clean, normalize } from './catalog.mjs';
import { safeURL } from './network.mjs';
import { parseFeed, text } from './sources.mjs';
import { selectItems } from './items.mjs';

const newsroom = /(?:news|press|stories|media-cent(?:er|re)|aktuelles|nachrichten|not[ií]cias?|actualit[eé]s|comunicados|notizie|nyheter|nieuws|ข่าว|新闻|新聞|动态|動態|报道|報道|ニュース|お知らせ|プレスリリース|소식|뉴스|أخبار|новости)/iu;
const untrusted = /(?:^|[./_-])(?:blogs?|forums?|wiki|people|users?|profiles?|students?|events?|jobs?|careers?|login|logout|calendar|admin|search|redirect|accounts?|comments?|members?|wp-admin|uploads?)(?:[./_-]|$)/i;
const articlePath = /^\/[\p{L}\p{N}._%/-]{5,}$/u;

export function visibleURL(value, base, school) {
  const u = safeURL(value, base);
  if (!u || !school.owns(u.href) || u.search || untrusted.test(u.hostname + u.pathname)) return;
  const prefix = u.hostname === school.host ? '' : u.hostname.slice(0, -school.host.length - 1);
  if (!/^(?:www\.)?(?:news|newsroom|media|press|www|www2|stories|communications)?$/.test(prefix)) return;
  try {
    if (untrusted.test(decodeURIComponent(u.pathname))) return;
  } catch { return; }
  return u;
}

export function candidateLinks(html, base, school) {
  const doc = parse(html);
  const candidates = new Map();
  for (const link of [...all(doc, 'link'), ...all(doc, 'a')]) {
    const { href, type, title, rel } = link.attributes;
    // Convert explicit HTTP links to HTTPS before the same URL and ownership checks.
    if (typeof href !== 'string') continue;
    const u = visibleURL(href.replace(/^http:\/\//i, 'https://'), base, school);
    if (!u || /^\/_blank\/?$/i.test(u.pathname) || u.href === base || candidates.has(u.href)) continue;
    const label = clean(title || text(link)).replace(/[^\p{L}\p{N} -]/gu, '').slice(0, 64);
    const path = decodeURIComponent(u.pathname);
    let kind;
    if (/rss|atom/i.test(type) || /(?:\/feeds?\/\w+|\/(?:feed|rss|atom)(?:\.xml)?\/?|\.rss|\.atom)$/i.test(path)) kind = 'feed';
    else if (/sitemap/i.test(rel + ' ' + path)) kind = 'sitemap';
    else if (link.name === 'a' && newsroom.test(label + ' ' + u.hostname + path)
      && !/(?:newsletters?|subscribe|impressum|expression|contact|categories|topics|for-journalists)/i.test(label + ' ' + path)
      && path.length < 100 && !/\d{4}[-/]/.test(path)) kind = 'list';
    if (kind) candidates.set(u.href, { kind, url: u.href, label, from: base });
    if (candidates.size === 24) break;
  }
  // A generic "Read more" article must not displace a linked official news index.
  const score = ({kind,url}) => {
    if (kind === 'feed') return 0;
    const path = new URL(url).pathname;
    if (kind === 'sitemap') return 2;
    return path === '/' || /\/(?:news|press|stories|newsroom|latest|news-center)\/?$/i.test(path) ? 1 : 3;
  };
  return [...candidates.values()].sort((a,b) => score(a)-score(b));
}

export function sitemapLinks(xml) {
  if (/<!DOCTYPE/i.test(xml) || !/<(?:urlset|sitemapindex)\b/i.test(xml)) return [];
  return [...xml.matchAll(/<loc>\s*([^<]+?)\s*<\/loc>/gi)].slice(0, 3000).map(m => decodeHTML(m[1]));
}

function publicationDate(value) {
  const match = /^([A-Z][a-z]+) (\d{1,2}), (20\d\d)$/.exec(value);
  if (!match) return value;
  const month = 'January February March April May June July August September October November December'
    .split(' ').indexOf(match[1]) + 1;
  return month ? [match[3], String(month).padStart(2, '0'), match[2].padStart(2, '0')].join('-') : value;
}

export function articleDetails(html, url, note) {
  const doc = parse(html);
  const meta = new Map(all(doc, 'meta').map(({ attributes: a }) => [a.property || a.name || a.itemprop, a.content]));
  const canonical = all(doc, 'link').find(n => n.attributes.rel === 'canonical')?.attributes.href || meta.get('og:url');
  if (safeURL(canonical, url)?.href !== url) return note('canonical');
  let date = meta.get('article:published_time') || meta.get('datePublished');
  let headline = meta.get('og:title');
  let article = meta.get('og:type') === 'article' || !!meta.get('article:published_time');
  for (const script of all(doc, 'script')) {
    if (script.attributes.type !== 'application/ld+json') continue;
    try {
      const data = JSON.parse(script.children[0]?.value);
      const news = [data['@graph'] || data].flat().find(x => ['Article', 'NewsArticle'].includes(x?.['@type']));
      if (news) {
        date ||= news.datePublished;
        headline ||= news.headline;
        article = true;
      }
    } catch { /* ignore malformed structured data */ }
  }
  // Explicit article-level publication metadata only. Never a generic page timestamp.
  if (!date) {
    const dates = all(doc, 'article').flatMap(node => all(node, 'time'))
      .filter(t => t.parent.attributes.class?.split(/\s+/).includes('article-published'));
    if (dates.length === 1 && /This article was published on/i.test(text(dates[0].parent))) {
      date = dates[0].attributes.datetime;
      article = true;
    }
  }
  const headings = all(doc, 'h1').map(h => clean(text(h)));
  const title = headings.length === 1 ? headings[0] : headings.find(t => normalize(t) === normalize(decodeHTML(headline || '')));
  const language = one(doc, 'html')?.attributes.lang;
  if (!article || !date || !language) return note('article-metadata');
  if (!title || title.length < 6 || !normalize(decodeHTML(headline || '')).includes(normalize(title))) return note('headline');
  try {
    return { title, date: publicationDate(date), url, language: Intl.getCanonicalLocales(language)[0] };
  } catch { return note('language'); }
}

// Follow one same-origin trailing-slash correction. The destination still goes
// through ownership, robots, rate limiting, DNS and canonical validation.
export async function loadSource(url, school, load, note = () => {}) {
  try { return { url, body: await load(url) }; }
  catch (error) {
    if (![301,302,307,308].includes(error.status)) throw error;
    const next = visibleURL(error.location, url, school);
    if (!next || next.href === url || next.href.replace(/\/$/, '') !== url.replace(/\/$/, '')) throw error;
    note('slash-redirect');
    return { url: next.href, body: await load(next.href) };
  }
}

// Discovery and every subsequent refresh share the same article-level checks.
// Never infer publication dates from sitemap lastmod, a URL, or the crawl time.
export async function verifiedItems(source, school, load, now, maxArticles = 4, note = () => {}) {
  let base = visibleURL(source.url, school.website, school);
  if (!base || !['list', 'feed', 'sitemap'].includes(source.kind))
    throw Object.assign(Error('Invalid source'), { category: 'source-policy' });
  const {url: final, body} = await loadSource(base.href, school, load, note);
  base = new URL(final);
  const profile = { name: school.query, list: base.href, path: articlePath };
  const isFeed = source.kind === 'feed';
  let rows;
  if (isFeed) {
    try { rows = selectItems(parseFeed(body), profile, now); }
    catch { throw Object.assign(Error('Invalid feed'), { category: 'feed-parse' }); }
    if (!rows.length) note('feed-empty-or-stale');
  }
  else if (source.kind === 'sitemap') rows = sitemapLinks(body).map(url => ({ url }));
  else rows = all(parse(body), 'a').map(a => ({ url: a.attributes.href }));
  const links = new Map();
  for (const row of rows) {
    const u = visibleURL(row.url, base, school);
    if (!u || u.origin !== base.origin || u.href === base.href || !articlePath.test(u.pathname)
      || !newsroom.test(decodeURIComponent(u.hostname + u.pathname))
      || /\.(?:xml|pdf|jpg|png|zip|rss)$/i.test(u.pathname)) continue;
    if (!isFeed && (/\/(?:topics?|categories|tags?|taxonomy|archives?|authors?)\//i.test(u.pathname)
      || !/\/(?:[^/]*[-_][^/]{4,}|\d{4,}[^/]*|[^/]{16,})\/?$/.test(u.pathname))) continue;
    links.set(u.href, row);
    if (links.size >= 200) break;
  }
  if (!links.size) note('no-article-links');
  const items = [];
  let failure;
  const datedPath = url => Number(/\/20\d\d[/-]\d\d[/-]/.test(url));
  const ranked = [...links].sort(([a], [b]) => datedPath(b) - datedPath(a));
  for (const [url, row] of ranked.slice(0, maxArticles)) {
    try {
      const page = await loadSource(url, school, load, note);
      const article = articleDetails(page.body, page.url, note);
      if (!article) continue;
      const [item] = selectItems([article], { ...profile, language: article.language }, now);
      if (!item) { note('item-invalid-or-stale'); continue; }
      if (isFeed && (normalize(row.title) !== normalize(item.title)
        || Math.abs(Date.parse(item.publishedAt) - Date.parse(row.publishedAt)) > 86400_000)) { note('feed-mismatch'); continue; }
      if (!items.some(i => normalize(i.title) === normalize(item.title))) items.push(item);
    } catch (error) {
      failure = error;
      if ([403, 429].includes(error.status)) break;
    }
  }
  if (failure && !items.length) throw failure;
  return items.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
}
