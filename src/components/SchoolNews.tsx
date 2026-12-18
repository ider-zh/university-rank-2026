import { useEffect, useRef, useState } from 'react';
import type { Locale } from '../lib/catalog-types';

type NewsItem = {
  title: string;
  url: string;
  publishedAt: string;
  source: string;
  language: string;
  sourceType: 'official' | 'media';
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
    || !utcTime(item.publishedAt)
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

export function NewsList({ items, locale }: { items: NewsItem[]; locale: Locale }) {
  const section = useRef<HTMLElement>(null);
  useEffect(() => {
    // The browser's initial fragment lookup runs before the API response.
    if (location.hash === '#news') section.current?.scrollIntoView({ behavior: 'instant' });
  }, [items]);
  if (!items.length) return null;
  const zh = locale === 'zh';
  const heading = zh ? '最新新闻' : 'Latest news';
  const dates = new Intl.DateTimeFormat(locale, {
    timeZone: 'UTC', year: 'numeric', month: 'short', day: 'numeric',
  });
  const languages = new Intl.DisplayNames([locale], { type: 'language' });
  const types = zh ? { official: '校方', media: '媒体' } : { official: 'Official', media: 'Media' };
  return (
    <section id="news" ref={section} className="border-t border-line py-9" aria-label={heading}>
      <h2 className="mb-3 text-lg font-semibold">{heading}</h2>
      <ul className="divide-y divide-line">
        {items.map(item => (
          <li key={item.url}>
            <a href={item.url} target="_blank" rel="noopener noreferrer" hrefLang={item.language}
              className="group grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 py-4 sm:grid-cols-[8rem_1fr_auto] sm:gap-x-6">
              <time dateTime={item.publishedAt} className="text-xs leading-6 text-muted tabular-nums">
                {dates.format(new Date(item.publishedAt))}
              </time>
              <span className="col-start-1 min-w-0 wrap-anywhere sm:col-start-2">
                <span lang={item.language} dir="auto"
                  className="display block text-lg leading-snug font-semibold underline-offset-4 group-hover:text-accent group-hover:underline">
                  {item.title}
                </span>
                <span className="mt-1 flex flex-wrap items-baseline gap-x-3 text-xs leading-6 text-muted">
                  <span className="font-semibold text-accent">{types[item.sourceType]}</span>
                  <bdi>{item.source}</bdi>
                  <span>{languages.of(new Intl.Locale(item.language).baseName) || item.language}</span>
                </span>
              </span>
              <span aria-hidden="true" className="col-start-2 row-start-1 text-lg text-accent sm:col-start-3">↗</span>
              <span className="sr-only">{zh ? '在新标签页打开原文' : 'Open original in a new tab'}</span>
            </a>
          </li>
        ))}
      </ul>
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
