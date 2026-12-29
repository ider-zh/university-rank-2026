import { clean, normalize } from './catalog.mjs';

const maxAge = 30 * 86400_000;

export function articleURL(value, profile) {
  const base = new URL(profile.list);
  if (!clean(value) || !URL.canParse(value, base)) return;
  const url = new URL(value, base);
  // Some links from Tsinghua's own list are still absolute HTTP URLs.
  if (url.protocol === 'http:' && profile.upgrade) url.protocol = 'https:';
  if (url.protocol !== 'https:' || url.origin !== base.origin || url.username || url.password
    || !profile.path.test(url.pathname)) return;
  return url.origin + url.pathname;
}

export function timestamp(input) {
  let date = clean(input);
  // Cornell Chronicle uses the RFC 822 US zone abbreviations.
  date = date.replace(/ EST$/, ' -0500').replace(/ EDT$/, ' -0400');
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

export function selectItems(rows, profile, now, { maxAgeMs = maxAge } = {}) {
  return latestItems(rows.flatMap(row => {
    const title = clean(row?.title);
    const url = articleURL(row?.url, profile);
    const date = timestamp(row?.date);
    if (!url || url.length > 4096 || !title || title.length > 1024 || /[<>\u0000-\u001f]/.test(title)
      || (profile.accept && !profile.accept(row)) || !Number.isFinite(date)
      || date > now || now - date > maxAgeMs) return [];
    return [{
      title, url, publishedAt: new Date(date).toISOString(), source: profile.name,
      language: profile.language ?? 'en', sourceType: profile.media ? 'media' : 'official',
    }];
  }));
}

export function latestItems(items) {
  const titles = new Set(), urls = new Set();
  return items.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt)).filter(item => {
    const key = normalize(item.title);
    const link = item.url.replace(/\/$/, '');
    if (titles.has(key) || urls.has(link)) return false;
    titles.add(key);
    urls.add(link);
    return true;
  }).slice(0, 5);
}
