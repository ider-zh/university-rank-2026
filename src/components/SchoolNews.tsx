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

export async function loadNews(id: string, apiBase: string, signal: AbortSignal): Promise<NewsItem[]> {
  if (!/^Q[1-9]\d*$/.test(id)) return [];
  const base = apiBase.trim().replace(/\/+$/, '');
  try {
    const response = await fetch(base + '/api/v1/schools/' + id + '/news', {
      signal, mode: 'cors', cache: 'no-store', credentials: 'omit', redirect: 'error',
    });
    if (!response.ok) return [];
    const data = await response.json();
    if (signal.aborted || data?.schemaVersion !== 1 || data.entityId !== id
      || !Array.isArray(data.items) || !data.items.length || !utcTime(data.updatedAt)) return [];
    const items: NewsItem[] = data.items.filter(validItem);
    return items
      .sort((a, b) => Date.parse(b.publishedAt) - Date.parse(a.publishedAt))
      .slice(0, 5);
  } catch {
    // News is optional. A failed request must leave the rest of the profile intact.
    return [];
  }
}

const labels = {
  zh: { heading: '最新新闻', today: '今天', open: '在新标签页打开原文' },
  en: { heading: 'Latest news', today: 'Today', open: 'Open original in a new tab' },
  ja: { heading: '最新ニュース', today: '今日', open: '原文を新しいタブで開く' },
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

export function NewsList({ items, locale }: { items: NewsItem[]; locale: NewsLocale }) {
  const now = useLocalDay();
  const section = useRef<HTMLElement>(null);
  const candidate = items.find(licensed);
  const [loaded, setLoaded] = useState('');
  const path = candidate?.image?.path;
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
    const link = document.querySelector<HTMLAnchorElement>('[data-locale-switch]');
    const sync = () => { if (link) link.hash = location.hash === '#news' ? 'news' : ''; };
    sync();
    window.addEventListener('hashchange', sync);
    return () => window.removeEventListener('hashchange', sync);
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
        className="group block min-w-0 wrap-anywhere">
        {featured && <img src={path} alt="" onError={() => setLoaded('')}
          className="mb-4 aspect-[2/1] w-full bg-black object-contain" />}
        <span lang={translated ? entry.language : item.language} dir="auto"
          className={'display block font-semibold leading-snug underline-offset-4 group-hover:text-accent group-hover:underline ' +
            (featured ? 'text-xl md:text-2xl' : 'text-lg')}>
          {translated ? entry.title : item.title} <span aria-hidden="true" className="text-sm text-accent">↗</span>
        </span>
        {summary && <span lang={locale} dir="auto"
          className="mt-2 line-clamp-2 text-sm leading-6 text-muted" data-news-summary>{summary}</span>}
        <span className="mt-2 flex min-w-0 items-baseline gap-2 text-xs leading-5 text-muted sm:gap-3">
          <time dateTime={item.publishedAt} title={dates.format(new Date(item.publishedAt))}
            className="shrink-0 whitespace-nowrap font-semibold text-accent tabular-nums">{relativeDay(item.publishedAt, locale, now)}</time>
          {author && <bdi data-news-author className="min-w-0 max-w-[52%] truncate sm:max-w-[65%]">{author}</bdi>}
          {!translated && !sameLanguage && <span className="min-w-0 truncate">{languages.of(original.baseName) || item.language}</span>}
        </span>
        <span className="sr-only">{copy.open}</span>
      </a>
    );
  }

  const rest = items.filter(item => item !== lead);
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
    </section>
  );
}

export default function SchoolNews({ id, locale, apiBase = 'https://api.unirank.net' }: {
  id: string; locale: Locale; apiBase?: string;
}) {
  const [feed, setFeed] = useState<{ id: string; items: NewsItem[] } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    loadNews(id, apiBase, controller.signal).then(items => {
      if (!controller.signal.aborted) setFeed({ id, items });
    });
    return () => controller.abort();
  }, [id, apiBase]);
  return feed?.id === id ? <NewsList items={feed.items} locale={locale} /> : null;
}
