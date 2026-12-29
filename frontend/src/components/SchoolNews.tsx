import { useEffect, useRef, useState } from 'react';
import { differenceInCalendarDays, startOfTomorrow } from 'date-fns';
import type { Locale } from '../lib/catalog-types';

type NewsLocale = Locale | 'ja';
type NewsItem = {
  title: string;
  url: string;
  publishedAt: string;
  source: string;
  language: string;
  sourceType: 'official' | 'media';
  author?: string;
  summary?: string;
  summaryTranslations?: Partial<Record<NewsLocale, { summary: string; language: string }>>;
  translations?: Partial<Record<NewsLocale, {
    title: string; language: string; source: 'machine'; model: string; translatedAt: string;
  }>>;
  image?: { path: string; source: string; credit: string; license: string };
};

function utcTime(value: unknown): value is string {
  return typeof value === 'string'
    && /^\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value)
    && Number.isFinite(Date.parse(value))
    && new Date(value).toISOString().slice(0, 10) === value.slice(0, 10);
}

function validItem(value: unknown): value is NewsItem {
  if (!value || typeof value !== 'object') return false;
  const item = value as Partial<NewsItem>;
  if (typeof item.title !== 'string' || !item.title.trim()
    || typeof item.source !== 'string' || !item.source.trim()
    || !utcTime(item.publishedAt) || Date.parse(item.publishedAt) > Date.now()
    || (item.sourceType !== 'official' && item.sourceType !== 'media')
    || typeof item.language !== 'string' || !item.language
    || typeof item.url !== 'string' || !/^https:\/\/[^/]/i.test(item.url)
    || /[\s\\\u0000-\u001f]/.test(item.url)) return false;
  try {
    Intl.getCanonicalLocales(item.language);
    const url = new URL(item.url);
    return url.protocol === 'https:' && !url.username && !url.password;
  } catch {
    return false;
  }
}

type NewsPage = { items: NewsItem[]; nextCursor?: string };
const MAX_NEWS_ITEMS = 8;

export async function loadNews(id: string, apiBase: string, signal: AbortSignal, cursor?: string): Promise<NewsPage | null> {
  if (!/^Q[1-9]\d*$/.test(id)) return null;
  const base = apiBase.trim().replace(/\/+$/, '');
  try {
    const query = cursor ? '?' + new URLSearchParams({ cursor }) : '';
    const response = await fetch(base + '/api/v1/schools/' + id + '/news' + query, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]), mode: 'cors', cache: 'no-store', credentials: 'omit', redirect: 'error',
    });
    if (response.status === 404 || response.status === 410) return {items:[]};
    if (!response.ok) return null;
    const data = await response.json();
    if (signal.aborted || data?.schemaVersion !== 1 || data.entityId !== id
      || !Array.isArray(data.items) || !utcTime(data.updatedAt)) return null;
    const items: NewsItem[] = data.items.filter(validItem);
    items.sort((a, b) => Date.parse(b.publishedAt) - Date.parse(a.publishedAt));
    items.splice(MAX_NEWS_ITEMS);
    const nextCursor = items.length === MAX_NEWS_ITEMS
      && typeof data.nextCursor === 'string' && data.nextCursor ? data.nextCursor : undefined;
    return { items, nextCursor };
  } catch {
    // News is optional. A failed request must leave the rest of the profile intact.
    return null;
  }
}

type Feed = NewsPage & { used: Set<string> };

export function appendPage(page: NewsPage, feed?: Feed): Feed {
  const items: NewsItem[] = [];
  const urls = new Set<string>();
  const used = new Set(feed?.used);
  if (feed?.nextCursor) used.add(feed.nextCursor);
  for (const item of [...(feed?.items ?? []), ...page.items]) {
    if (items.length >= MAX_NEWS_ITEMS) break;
    if (urls.has(item.url)) continue;
    urls.add(item.url);
    items.push(item);
  }
  const added = items.length > (feed?.items.length ?? 0);
  const nextCursor = items.length < MAX_NEWS_ITEMS
    && added && page.nextCursor && !used.has(page.nextCursor) ? page.nextCursor : undefined;
  return { items, nextCursor, used };
}

const labels = {
  zh: { heading: '最新新闻', today: '今天', open: '在新标签页打开原文',
    more: '查看更早新闻', loading: '正在加载更早新闻…', retry: '重新加载更早新闻', count: (n: number) => '已显示 ' + n + ' 条新闻' },
  en: { heading: 'Latest news', today: 'Today', open: 'Open original in a new tab',
    more: 'View older news', loading: 'Loading older news…', retry: 'Retry loading older news', count: (n: number) => n + (n === 1 ? ' article shown' : ' articles shown') },
  ja: { heading: '最新ニュース', today: '今日', open: '原文を新しいタブで開く',
    more: '以前のニュースを見る', loading: '以前のニュースを読み込み中…', retry: '以前のニュースを再読み込み', count: (n: number) => 'ニュースを' + n + '件表示しました' },
};

export function relativeDay(value: string, locale: NewsLocale, now: number) {
  if (!utcTime(value) || Date.parse(value) > now) return '';
  const days = differenceInCalendarDays(now, new Date(value));
  if (!days) return labels[locale].today;
  if (locale === 'zh') return days + ' 天前';
  if (locale === 'ja') return days + '日前';
  return days + (days === 1 ? ' day ago' : ' days ago');
}

function useLocalDay() {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    let timer: number;
    function update() {
      window.clearTimeout(timer);
      const current = Date.now();
      setNow(current);
      timer = window.setTimeout(update, startOfTomorrow().getTime() - current + 20);
    }
    update();
    document.addEventListener('visibilitychange', update);
    window.addEventListener('pageshow', update);
    window.addEventListener('focus', update);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', update);
      window.removeEventListener('pageshow', update);
      window.removeEventListener('focus', update);
    };
  }, []);
  return now;
}

function licensed(item: NewsItem) {
  const image = item.image;
  return image?.license === 'Public domain'
    && typeof image.credit === 'string' && image.credit.trim()
    && /^\/news\/[a-z0-9_-]+\.(png|jpe?g|webp)$/.test(image.path)
    && /^https:\/\/commons\.wikimedia\.org\/wiki\/File:[^\s]+$/.test(image.source);
}

export function NewsList({ items, locale, nextCursor, loadPage, imageBase }: NewsPage & {
  locale: NewsLocale;
  imageBase?: string;
  loadPage?: (cursor: string, signal: AbortSignal) => Promise<NewsPage | null>;
}) {
  const now = useLocalDay();
  const section = useRef<HTMLElement>(null);
  const [feed, setFeed] = useState(() => appendPage({ items, nextCursor }));
  const [status, setStatus] = useState<'idle' | 'loading' | 'retry'>('idle');
  const pending = useRef<AbortController | null>(null);
  const firstAdded = useRef<HTMLAnchorElement>(null);
  const [focusItem, setFocusItem] = useState<NewsItem>();
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => { firstAdded.current?.focus(); }, [focusItem]);

  async function more(button: HTMLButtonElement) {
    if (!loadPage || !feed.nextCursor || pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setStatus('loading');
    const page = await loadPage(feed.nextCursor, controller.signal);
    if (controller.signal.aborted) return;
    pending.current = null;
    if (!page) {
      setStatus('retry');
      return;
    }
    const updated = appendPage(page, feed);
    if (document.activeElement === button) setFocusItem(updated.items[feed.items.length]);
    setFeed(updated);
    setStatus('idle');
  }

  // Keep the featured image and the #news scroll target tied to the first page.
  const candidate = items.find(licensed);
  const [loaded, setLoaded] = useState('');
  const path = imageBase && candidate?.image ? imageBase + candidate.image.path.slice(1) : undefined;
  useEffect(() => {
    if (!path) return;
    const preview = new Image();
    preview.onload = () => { if (preview.naturalWidth > 0) setLoaded(path); };
    preview.src = path;
    return () => { preview.onload = null; };
  }, [path]);
  useEffect(() => {
    if (!items.length) return;
    if (location.hash === '#news') section.current?.scrollIntoView({ behavior: 'instant' });
  }, [items]);
  if (!items.length) return null;
  const lead = path && loaded === path ? candidate : undefined;
  const copy = labels[locale];
  const dates = new Intl.DateTimeFormat(locale, {
    year: 'numeric', month: 'long', day: 'numeric',
  });
  const languages = new Intl.DisplayNames([locale], { type: 'language' });

  function story(item: NewsItem, featured = false) {
    const entry = item.translations?.[locale];
    const translated = entry?.source === 'machine' && typeof entry.title === 'string'
      && entry.title.trim() && entry.language === (locale === 'zh' ? 'zh-Hans' : locale);
    const author = typeof item.author === 'string' ? item.author.trim() : '';
    const localized = item.summaryTranslations?.[locale];
    const original = new Intl.Locale(item.language);
    const sameLanguage = original.language === locale && (locale !== 'zh' || original.maximize().script === 'Hans');
    const summary = typeof item.summary !== 'string' || !item.summary.trim() ? '' :
      sameLanguage ? item.summary.trim() :
      localized?.language === (locale === 'zh' ? 'zh-Hans' : locale) && typeof localized.summary === 'string'
        ? localized.summary.trim() : '';
    return (
      <a href={item.url} target="_blank" rel="noopener noreferrer" hrefLang={item.language}
        ref={item === focusItem ? firstAdded : undefined}
        className="group block min-w-0 wrap-anywhere">
        {featured && <img src={path} alt="" onError={() => setLoaded('')}
          className="mb-4 aspect-[2/1] w-full bg-black object-contain" />}
        <span lang={translated ? entry.language : item.language} dir="auto"
          className={'display block text-balance font-semibold leading-snug underline-offset-4 group-hover:text-accent group-hover:underline ' +
            (featured ? 'text-xl md:text-2xl' : 'text-lg')}>
          {translated ? entry.title : item.title} <span aria-hidden="true" className="text-sm text-accent">↗</span>
        </span>
        {summary && <span lang={locale} dir="auto"
          className="mt-2 block text-sm leading-6 text-muted" data-news-summary>{summary}</span>}
        <span className="mt-2 flex flex-wrap min-w-0 items-baseline gap-2 text-xs leading-5 text-muted sm:gap-3">
          <time dateTime={item.publishedAt} title={dates.format(new Date(item.publishedAt))}
            className="shrink-0 whitespace-nowrap font-semibold text-accent tabular-nums">{relativeDay(item.publishedAt, locale, now)}</time>
          {author && <bdi data-news-author className="min-w-0 wrap-anywhere">{author}</bdi>}
          {!translated && !sameLanguage && <span className="min-w-0 wrap-anywhere">{languages.of(original.baseName) || item.language}</span>}
        </span>
        <span className="sr-only">{copy.open}</span>
      </a>
    );
  }

  const rest = feed.items.filter(item => item !== lead);
  return (
    <section id="news" ref={section} className="border-t border-line py-9" aria-label={copy.heading}
      data-layout={lead ? 'feature' : 'digest'}>
      <h2 className="mb-5 border-b-2 border-ink pb-4 text-lg font-semibold">{copy.heading}</h2>
      <div className={lead && rest.length ? 'grid gap-6 md:grid-cols-2 md:gap-10' : ''}>
        {lead?.image && <figure className="min-w-0 max-w-2xl">
          {story(lead, true)}
        </figure>}
        {!!rest.length && <ul className={lead ? 'divide-y divide-line' :
          'grid gap-x-10 ' + (rest.length > 1 ? 'md:grid-cols-2' : '')}>
          {rest.map((item, index) => (
            <li key={item.url} className={'min-w-0 pb-4 ' + (index ? 'border-line border-t pt-4 ' : '') +
              (!lead && index === 1 ? 'md:border-0 md:pt-0' : '')}>
              {story(item)}
            </li>
          ))}
        </ul>}
      </div>
      <span role="status" className="sr-only">
        {status === 'idle' ? feed.used.size > 0 && copy.count(feed.items.length) : copy[status]}
      </span>
      {feed.nextCursor && loadPage && <div className="mt-4 flex justify-center">
        <button type="button" aria-disabled={status === 'loading'} onClick={event => more(event.currentTarget)}
          className="min-h-11 rounded border border-line px-4 py-2 text-sm font-semibold text-accent hover:underline">
          {status === 'loading' || status === 'retry' ? copy[status] : copy.more}
        </button>
      </div>}
    </section>
  );
}

type NewsProps = { id: string; locale: NewsLocale; apiBase: string; imageBase:string };

function SchoolFeed({ id, locale, apiBase, imageBase }: NewsProps) {
  const [page, setPage] = useState<NewsPage | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    async function refresh() {
      if (pending) return;
      pending = true;
      const result = await loadNews(id, apiBase, controller.signal);
      pending = false;
      if (result && !controller.signal.aborted) setPage(result);
    }
    void refresh();
    window.addEventListener('unirank:refresh',refresh,{signal:controller.signal});
    return () => controller.abort();
  }, [id, apiBase]);
  return page && <NewsList key={JSON.stringify(page)} {...page} locale={locale} imageBase={imageBase}
    loadPage={(cursor, signal) => loadNews(id, apiBase, signal, cursor)} />;
}

export default function SchoolNews(props: NewsProps) {
  return <SchoolFeed key={JSON.stringify([props.id, props.locale, props.apiBase])} {...props} />;
}
