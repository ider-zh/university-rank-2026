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
  accountId: string;
  externalOnly?: boolean;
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
export type Article = Pick<Video,'platform'|'accountId'|'id'|'url'|'title'|'language'|'translation'|'kind'> & { date:string };
export type PickLink = Pick<Video,'id'|'url'|'title'|'language'|'translation'>;

type Row = Record<string, unknown>;
const row = (v: unknown): v is Row => !!v && typeof v === 'object' && !Array.isArray(v);
const text = (v: unknown) => typeof v === 'string' ? v.trim() : '';
const positive = (v: unknown) => typeof v === 'number' && Number.isSafeInteger(v) && v > 0 ? v : undefined;
const approved = (v: Row) => (v.status === undefined || v.status === 'verified') &&
  ['verified','approved','authorized','public','is_primary','signed_off'].every(key=>v[key] === undefined || v[key] === true) &&
  (v.active == null || v.active === true) && (v.withdrawn === undefined || v.withdrawn === false) &&
  v.revoked_at == null && v.withdrawn_at == null &&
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
      if (!row(item) || !approved(item) || (item.qid !== undefined && item.qid !== id)) continue;
      const platform = platformOf(item);
      const account_id = text(item.account_id);
      if (!platform || !account_id || account_id !== item.account_id) continue;
      if (platform==='youtube' && (!/^UC[\w-]{22}$/.test(account_id) || item.url!=='https://www.youtube.com/channel/'+account_id)) continue;
      if (platform==='bilibili' && (!/^[1-9]\d*$/.test(account_id) || item.url!=='https://space.bilibili.com/'+account_id)) continue;
      result.set(platform + ':' + account_id, { platform, account_id, url: text(item.url), name: text(item.name) || account_id });
    }
  }
  const list = [...result.values()];
  return list.filter(a=>!list.some(b=>a!==b && a.platform===b.platform));
}

// Pinned evidence for the exact school, channel, work, article URL and civil date.
const evidence = new Map([['Q39913',{
  single:'ebE4rCd+oa+DlTnJE8g+LfMLGLA18TYRlwR1kvlZadg=',
  series:'3r5g7lw2QJJR9tXtTXyVHSPGo0mRkdIiaJL8DeOGmIg=',
  picks:'oO5OW3z8EFzlG3N6vifVv6Hq1cgFy7vJDBRCirlMTSs=',
}]]);

async function matches(parts: string[], expected: string) {
  if (!globalThis.crypto?.subtle || parts.some(v=>/[\r\n]/.test(v))) return false;
  const bytes = new TextEncoder().encode(parts.join('\n'));
  const digest = await crypto.subtle.digest('SHA-256',bytes);
  return btoa(String.fromCharCode(...new Uint8Array(digest)))===expected;
}

export function nextExpiry(data: unknown) {
  if (!row(data)) return;
  const now = Date.now();
  const times = [data,...[data.accounts,data.items,data.episodes].flatMap(items=>Array.isArray(items)?items:[])]
    .filter(row).map(item=>Date.parse(text(item.expires_at))).filter(time=>time>now);
  return times.length ? Math.min(...times)-now : undefined;
}

function titleFields(item: Row, locale: Language) {
  const title = text(item.title);
  const localized = row(item.translations) ? item.translations[locale] : undefined;
  const translation = text(row(localized) ? localized.title : localized);
  const language = text(item.language);
  return { title, translation: translation && translation !== title ? translation : undefined,
    language: /^[a-z]{2,3}(-[\w]{2,8})*$/i.test(language) ? language : undefined };
}

export async function universityArticles(data: unknown, id: string, locale: Language): Promise<Article[]> {
  const binding = evidence.get(id);
  if (!binding || !row(data) || data.qid!==id || !approved(data) || !Array.isArray(data.items)) return [];
  const posts = new Map<string,Article>();
  for (const item of data.items) {
    if (!row(item) || !approved(item) || (item.qid!==undefined && item.qid!==id) ||
        item.source_kind!=='university_article' || (item.kind!=='single' && item.kind!=='series') || item.embeddable!==false ||
        item.published_at!==null || !text(item.title)) continue;
    const {platform,account_id:accountId,id:work,url,published_date:date,kind} = item;
    if (kind==='series' && (item.selected_count!==4 || item.episode_count!=null)) continue;
    if ((platform!=='youtube' && platform!=='bilibili') || typeof accountId!=='string' || typeof work!=='string' ||
        typeof url!=='string' || typeof date!=='string' || !/^\d{4}-\d\d-\d\d$/.test(date)) continue;
    if (await matches([id,platform,accountId,work,url,date],binding[kind]))
      posts.set(work,{platform,accountId,id:work,url,date,kind,...titleFields(item,locale)});
  }
  return [...posts.values()].sort((a,b)=>b.date.localeCompare(a.date));
}

export async function selectedPosts(data: unknown, id:string, article:Article, locale:Language):Promise<PickLink[]> {
  const binding = evidence.get(id);
  if (!binding || article.kind!=='series' || !row(data) || !approved(data) || data.qid!==id ||
      data.id!==article.id || data.platform!==article.platform ||
      (data.account_id!==undefined && data.account_id!==article.accountId) ||
      (data.source_kind!==undefined && data.source_kind!=='university_article') ||
      (data.url!==undefined && data.url!==article.url) || (data.selected_count!==undefined && data.selected_count!==4) ||
      (data.published_date!==undefined && data.published_date!==article.date) ||
      !Array.isArray(data.episodes) || data.episodes.length!==4) return [];
  const picks:PickLink[] = [];
  for (const item of data.episodes) {
    if (!row(item) || !approved(item) || (item.qid!==undefined && item.qid!==id) ||
        item.platform!==article.platform || item.account_id!==article.accountId || item.kind!=='single' ||
        item.embeddable!==false || !text(item.title) || typeof item.id!=='string' || !/^[\w-]{11}$/.test(item.id) ||
        (item.url!=='https://youtu.be/'+item.id && item.url!=='https://www.youtube.com/watch?v='+item.id)) return [];
    picks.push({id:item.id,url:item.url,...titleFields(item,locale)});
  }
  return await matches(picks.map(p=>p.id),binding.picks) ? picks : [];
}

export function ownedBy(accounts: Account[], platform: Platform, accountId: unknown) {
  return accounts.some(a=>a.platform===platform && a.account_id===accountId);
}

function thumbnail(value: unknown, api: string) {
  const path = text(value);
  if (/^\/api\/[\w./-]+$/.test(path) && !path.includes('..')) return api + path;
  const url = URL.parse(path);
  if (url && !url.username && !url.password && ['https://api.unirank.net', 'https://cdn.knogen.com:10444', 'https://wsrv.nl'].includes(url.origin))
    return url.href;
}

export function videos(data: unknown, id: string, locale: Language, api: string, owners: Account[], series?: Video) {
  if (!row(data) || data.qid !== id || !approved(data) ||
      (series && (data.id !== series.id || data.platform !== series.platform ||
        (data.account_id!==undefined && data.account_id!==series.accountId)))) return [];
  const items = series ? data.episodes : data.items;
  if (!Array.isArray(items)) return [];
  const result = new Map<string, Video>();
  for (const item of items) {
    if (!row(item) || !approved(item) || (item.qid!==undefined && item.qid!==id)) continue;
    const platform = platformOf(item);
    const {kind} = item;
    const key = text(item.id);
    const fields = titleFields(item,locale);
    const accountId = item.account_id;
    const atom = item.source_kind==='youtube_atom';
    if ((platform !== 'youtube' && platform !== 'bilibili') || (kind !== 'single' && kind !== 'series') ||
        typeof accountId!=='string' || !ownedBy(owners,platform,accountId) ||
        (series && (platform !== series.platform || accountId!==series.accountId || kind !== 'single')) ||
        !fields.title || !/^[\w:-]{1,128}$/.test(key) || key!==item.id) continue;
    if (item.source_kind!==undefined && !atom && !['youtube_api','youtube_data_api','bilibili_api','platform_api'].includes(text(item.source_kind))) continue;
    const part = positive(item.part);
    const cid = /^[1-9]\d{0,19}$/.test(text(item.cid)) ? text(item.cid) : positive(item.cid)?.toString();
    if (kind==='single') {
      if (platform==='youtube' && (!/^[\w-]{11}$/.test(key) || item.url!=='https://www.youtube.com/watch?v='+key || part || cid)) continue;
      const bilibili = 'https://www.bilibili.com/video/'+key;
      if (platform==='bilibili' && (!/^BV[a-zA-Z0-9]{10}$/.test(key) ||
          (item.url!==bilibili && !(part && item.url===bilibili+'?p='+part)))) continue;
    }
    const unique = [platform, kind, key, part, cid].join('/');
    if (result.has(unique) && (atom || !result.get(unique)?.externalOnly)) continue;
    const date = text(item.published_at);
    const published = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(date) &&
      Number.isFinite(Date.parse(date)) && new Date(date).toISOString().slice(0,10)===date.slice(0,10) ? date : undefined;
    if (atom && (platform!=='youtube' || kind!=='single' || !published || series ||
        (item.channel_id!==undefined && item.channel_id!==accountId))) continue;
    const video: Video = {
      platform, kind, accountId, id: key, url: text(item.url), ...fields, part, cid, published, externalOnly:atom,
      image: atom ? undefined : thumbnail(item.thumbnail_url, api),
      duration: positive(item.duration_seconds), count: positive(item.episode_count),
    };
    if (platform === 'bilibili' && part) {
      const source = new URL(video.url);
      source.searchParams.set('p', String(part));
      video.url = source.href;
    }
    if (!atom && kind === 'single' && item.embeddable === true) {
      if (platform === 'youtube')
        video.player = 'https://www.youtube-nocookie.com/embed/' + key + '?autoplay=0';
      if (platform === 'bilibili') {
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
  return series ? list : list.sort((a,b) => time(b) - time(a));
}

export function duration(seconds: number) {
  const minutes = Math.floor(seconds / 60);
  return (minutes >= 60 ? Math.floor(minutes / 60) + ':' + String(minutes % 60).padStart(2,'0') : minutes) +
    ':' + String(seconds % 60).padStart(2,'0');
}
