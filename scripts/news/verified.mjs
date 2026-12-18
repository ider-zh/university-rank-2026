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

function visibleURL(value, base, school) {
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
    const u = visibleURL(href, base, school);
    if (!u || u.href === base || candidates.has(u.href)) continue;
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
  return [...candidates.values()];
}

export function sitemapLinks(xml) {
  if (/<!DOCTYPE/i.test(xml) || !/<(?:urlset|sitemapindex)\b/i.test(xml)) return [];
  return [...xml.matchAll(/<loc>\s*([^<]+?)\s*<\/loc>/gi)].slice(0, 3000).map(m => decodeHTML(m[1]));
}

function articleDetails(html, url) {
  const doc = parse(html);
  const meta = new Map(all(doc, 'meta').map(({ attributes: a }) => [a.property || a.name || a.itemprop, a.content]));
  const canonical = all(doc, 'link').find(n => n.attributes.rel === 'canonical')?.attributes.href || meta.get('og:url');
  if (safeURL(canonical, url)?.href !== url) return;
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
  const title = clean(text(one(doc, 'h1')));
  const language = one(doc, 'html')?.attributes.lang;
  if (!article || !date || !language || title.length < 6 || !normalize(headline).includes(normalize(title))) return;
  try {
    return { title, date, url, language: Intl.getCanonicalLocales(language)[0] };
  } catch { return; }
}

// Discovery and every subsequent refresh share the same article-level checks.
// Never infer publication dates from sitemap lastmod, a URL, or the crawl time.
export async function verifiedItems(source, school, load, now, maxArticles = 4) {
  const base = visibleURL(source.url, school.website, school);
  if (!base || !['list', 'feed', 'sitemap'].includes(source.kind)) throw Error('Invalid source');
  const body = await load(base.href);
  const profile = { name: school.query, list: base.href, path: articlePath };
  const isFeed = source.kind === 'feed';
  let rows;
  if (isFeed) rows = selectItems(parseFeed(body), profile, now);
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
  const items = [];
  let failure;
  const datedPath = url => Number(/\/20\d\d[/-]\d\d[/-]/.test(url));
  const ranked = [...links].sort(([a], [b]) => datedPath(b) - datedPath(a));
  for (const [url, row] of ranked.slice(0, maxArticles)) {
    try {
      const article = articleDetails(await load(url), url);
      if (!article) continue;
      const [item] = selectItems([article], { ...profile, language: article.language }, now);
      if (!item || (isFeed && (normalize(row.title) !== normalize(item.title)
        || Math.abs(Date.parse(item.publishedAt) - Date.parse(row.publishedAt)) > 86400_000))) continue;
      if (!items.some(i => normalize(i.title) === normalize(item.title))) items.push(item);
    } catch (error) {
      failure = error;
      if ([403, 429].includes(error.status)) break;
    }
  }
  if (failure && !items.length) throw failure;
  return items.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
}
