import type { Language } from './gaokao-copy';

const hosts = {
  youtube: ['youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'],
  bilibili: ['bilibili.com', 'www.bilibili.com', 'space.bilibili.com', 'm.bilibili.com'],
  facebook: ['facebook.com', 'www.facebook.com', 'm.facebook.com'],
  instagram: ['instagram.com', 'www.instagram.com'],
  x: ['x.com', 'www.x.com', 'twitter.com', 'www.twitter.com'],
  weibo: ['weibo.com', 'www.weibo.com', 'weibo.cn', 'm.weibo.cn'],
};
export type Platform = keyof typeof hosts;
export type Account = { platform: Platform; account_id: string; url: string; name: string };
export type Video = {
  platform: 'youtube' | 'bilibili';
  kind: 'single' | 'series';
  id: string;
  url: string;
  title: string;
  language?: string;
  translation?: string;
  player?: string;
  image?: string;
  published?: string;
  duration?: number;
  count?: number;
  part?: number;
  cid?: string;
};

type Row = Record<string, unknown>;
const row = (v: unknown): v is Row => !!v && typeof v === 'object' && !Array.isArray(v);
const text = (v: unknown) => typeof v === 'string' ? v.trim() : '';
const positive = (v: unknown) => typeof v === 'number' && Number.isSafeInteger(v) && v > 0 ? v : undefined;
const approved = (v: Row) => (v.status === undefined || v.status === 'verified') &&
  ['verified','approved','authorized','public','is_primary'].every(key=>v[key] === undefined || v[key] === true) &&
  (v.expires_at === undefined || Date.parse(text(v.expires_at)) > Date.now());

function platformOf(item: Row) {
  const name = text(item.platform);
  if (!Object.hasOwn(hosts, name)) return;
  const platform = name as Platform;
  const url = URL.parse(text(item.url));
  if (url?.protocol === 'https:' && !url.username && !url.password && hosts[platform].includes(url.host) &&
      url.pathname !== '/' && !/^\/(?:redirect|logout|intent|share|l\.php)(?:\/|$)/i.test(url.pathname)) return platform;
}

export function accounts(data: unknown, id: string) {
  const result = new Map<string, Account>();
  if (row(data) && data.qid === id && approved(data) && Array.isArray(data.accounts)) {
    for (const item of data.accounts) {
      if (!row(item) || !approved(item)) continue;
      const platform = platformOf(item);
      const account_id = text(item.account_id);
      if (!platform || !account_id) continue;
      result.set(platform + ':' + account_id, { platform, account_id, url: text(item.url), name: text(item.name) || account_id });
    }
  }
  return [...result.values()];
}

function thumbnail(value: unknown, api: string) {
  const path = text(value);
  if (/^\/api\/[\w./-]+$/.test(path) && !path.includes('..')) return api + path;
  const url = URL.parse(path);
  if (url && !url.username && !url.password && ['https://api.unirank.net', 'https://cdn.knogen.com:10444'].includes(url.origin))
    return url.href;
}

export function videos(data: unknown, id: string, locale: Language, api: string, series?: Video) {
  if (!row(data) || data.qid !== id || !approved(data) ||
      (series && (data.id !== series.id || data.platform !== series.platform))) return [];
  const items = series ? data.episodes : data.items;
  if (!Array.isArray(items)) return [];
  const result = new Map<string, Video>();
  for (const item of items) {
    if (!row(item) || !approved(item)) continue;
    const platform = platformOf(item);
    const {kind} = item;
    const key = text(item.id);
    const title = text(item.title);
    if ((platform !== 'youtube' && platform !== 'bilibili') || (kind !== 'single' && kind !== 'series') ||
        (series && (platform !== series.platform || kind !== 'single')) || !title || !/^[\w-]{1,128}$/.test(key)) continue;
    const part = positive(item.part);
    const cid = /^[1-9]\d{0,19}$/.test(text(item.cid)) ? text(item.cid) : positive(item.cid)?.toString();
    const unique = [platform, kind, key, part, cid].join('/');
    if (result.has(unique)) continue;
    const localized = row(item.translations) ? item.translations[locale] : undefined;
    const translation = text(row(localized) ? localized.title : localized);
    const language = text(item.language);
    const date = text(item.published_at);
    const video: Video = {
      platform, kind, id: key, url: text(item.url), title, part, cid,
      translation: translation && translation !== title ? translation : undefined,
      language: /^[a-z]{2,3}(-[\w]{2,8})*$/i.test(language) ? language : undefined,
      image: thumbnail(item.thumbnail_url, api),
      published: /^\d{4}-\d\d-\d\dT/.test(date) && Number.isFinite(Date.parse(date)) ? date : undefined,
      duration: positive(item.duration_seconds), count: positive(item.episode_count),
    };
    if (platform === 'bilibili' && part) {
      const source = new URL(video.url);
      source.searchParams.set('p', String(part));
      video.url = source.href;
    }
    if (kind === 'single' && item.embeddable === true) {
      if (platform === 'youtube' && /^[\w-]{11}$/.test(key))
        video.player = 'https://www.youtube-nocookie.com/embed/' + key + '?autoplay=0';
      if (platform === 'bilibili' && /^BV[a-zA-Z0-9]{10}$/.test(key)) {
        const query = new URLSearchParams({ bvid: key, autoplay: '0' });
        if (part) query.set('page', String(part));
        if (cid) query.set('cid', String(cid));
        video.player = 'https://player.bilibili.com/player.html?' + query;
      }
    }
    result.set(unique, video);
  }
  const list = [...result.values()];
  const time = (v: Video) => v.published ? Date.parse(v.published) : -Infinity;
  return series ? list : list.sort((a,b) => time(b) - time(a)).slice(0,4);
}

export function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return (minutes >= 60 ? Math.floor(minutes / 60) + ':' + String(minutes % 60).padStart(2,'0') : minutes) +
    ':' + String(seconds % 60).padStart(2,'0');
}
