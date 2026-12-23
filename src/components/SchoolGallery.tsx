import { useEffect, useRef, useState } from 'react';
import { mergeCampusUpdates, readManifest, altText, captionFor } from '../lib/campus.mjs';
import type { Locale } from '../lib/catalog-types';

type Credit = {
  author: string;
  title: string;
  license: string;
  licenseUrl: string;
  source: string;
};
type Photo = {
  streamed?: boolean;
  hash: string;
  url: string;
  width: number;
  height: number;
  caption: (string | null)[];
  affiliationPending?: boolean;
  rightsStatus?: 'licensed' | 'pending-rights';
  parts: number[] | null;
  total: number | null;
  low: boolean;
  small: boolean;
  credits: Credit[];
};
type Manifest = { preview?: boolean; pendingReview?: boolean; verified?: boolean; schemaVersion: number; release: string; id: string; photos: Photo[]; galleryStatus?: 'empty' | 'ready'; emptyReason?: string; runId?: string; generatedAt?: string };

declare const __CAMPUS_QA__: boolean;
const previewMode = import.meta.env.DEV || typeof __CAMPUS_QA__ !== 'undefined' && __CAMPUS_QA__ && import.meta.env.PUBLIC_CAMPUS_QA === 'loopback' && typeof window !== 'undefined' && window.location.hostname === '127.0.0.1';
const previewLabels = previewMode ? {
  zh: { small: '小图', pending: '校属待核', access: '待授权', checking: '待核实', verified: '已验证' },
  en: { small: 'Small image', pending: 'Affiliation pending', access: 'Authorization pending', checking: 'Verification pending', verified: 'Verified' },
} : null;

const playback = {
  zh: {pause: '暂停轮播', play: '播放轮播'},
  en: {pause: 'Pause slideshow', play: 'Play slideshow'},
  ja: {pause: 'スライドショーを一時停止', play: 'スライドショーを再生'},
};
const SLIDE_MS = 6000;

const PART_LABELS = ['subject', 'quality', 'composition', 'diversity'] as const;
const PART_LIMITS = [35, 30, 20, 15];

const labels: Record<Locale | 'ja', {
  heading: string; thumbs: string; score: string; credits: string; prev: string; next: string; close: string;
  subject: string; quality: string; composition: string; diversity: string; low: string; countUnit: string;
  rightsPending: string; emptyMessage: string; emptyAttempt: string;
}> = {
  zh: {
    heading: '校园相册', thumbs: '缩略图', score: '评分', credits: '图片来源与授权', prev: '上一张', next: '下一张', close: '关闭',
    subject: '主题', quality: '技术', composition: '构图', diversity: '多样性', low: '评分偏低', countUnit: '张',
    rightsPending: '权利待补', emptyMessage: '暂无可用校园图片', emptyAttempt: '最近一次尝试',
  },
  en: {
    heading: 'Campus gallery', thumbs: 'Thumbnails', score: 'Score', credits: 'Image credits and licenses', prev: 'Previous', next: 'Next', close: 'Close',
    subject: 'Subject', quality: 'Quality', composition: 'Composition', diversity: 'Diversity', low: 'Low score', countUnit: 'photos',
    rightsPending: 'Rights pending', emptyMessage: 'No available campus photos', emptyAttempt: 'Last attempt',
  },
  ja: {
    heading: 'キャンパス写真', thumbs: 'サムネイル', score: 'スコア', credits: '画像の出典とライセンス', prev: '前へ', next: '次へ', close: '閉じる',
    subject: '主題', quality: '技術', composition: '構図', diversity: '多様性', low: 'スコア低め', countUnit: '枚',
    rightsPending: '権利未確認', emptyMessage: 'キャンパス写真', emptyAttempt: '更新日',
  },
};

export default function SchoolGallery({ id, locale, release }: {
  id: string; locale: Locale | 'ja'; release: string;
}) {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [localOnly, setLocalOnly] = useState<Set<string>>(() => new Set());
  const [position, setIndex] = useState(0);
  const [paused, setPaused] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [touching, setTouching] = useState(false);
  const [hidden, setHidden] = useState(true);
  const [inView, setInView] = useState(false);
  const galleryRef = useRef<HTMLElement>(null);
  const lightRef = useRef<HTMLDialogElement>(null);
  const touchStart = useRef<number | null>(null);
  const thumbRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const t = labels[locale];
  const qa = manifest?.preview && locale !== 'ja' ? previewLabels?.[locale] : null;
  const captionIndex = locale === 'zh' ? 0 : locale === 'ja' ? 2 : 1;
  const storageKey = `unirank-gallery:index:${id}`;

  const apiBase = import.meta.env.PUBLIC_CAMPUS_API_BASE ?? '';

  useEffect(() => {
    setManifest(null);
    setIndex(0);
    setHovered(false);
    setFocused(false);
    setTouching(false);
    if (!/^Q[1-9]\d*$/.test(id)) return;
    const controller = new AbortController();
    let cancelled = false;
    // API first; a 404 / SPA HTML fallback / non-JSON body on either source
    // resolves to null, and the gallery simply stays hidden (no "no photos"
    // placeholder for schools that have never been discovered).
    const sources = apiBase
      ? [`${apiBase}/api/campus/v1/albums/${id}/manifest`, `/media/${release}/campus/${id}.json`]
      : [`/media/${release}/campus/${id}.json`];
    async function load() {
      for (const url of sources) {
        if (cancelled) return;
        try {
          const response = await fetch(url, { signal: controller.signal, credentials: 'omit' });
          const value = await readManifest(response, id, release, previewMode);
          if (cancelled) return;
          if (value) {
            base = value;
            setManifest(value);
            try {
              const raw = sessionStorage.getItem(storageKey);
              const parsed = raw == null ? 0 : Number.parseInt(raw, 10);
              const len = value.photos.length;
              setIndex(Number.isFinite(parsed) ? Math.max(0, Math.min(parsed, len - 1)) : 0);
            } catch {
              setIndex(0);
            }
            return;
          }
        } catch { /* fall through to the next source */ }
      }
    }
    let base: Manifest | null = null;
    let busy = false;
    async function refresh() {
      if (busy || cancelled || base?.preview || document.hidden) return;
      busy = true;
      try {
        const origin = apiBase || 'https://api.unirank.net';
        const response = await fetch(origin+'/api/campus/v1/updates/'+id, {
          credentials:'omit', cache:'no-store', signal:AbortSignal.any([controller.signal,AbortSignal.timeout(10000)])
        });
        if (response.status === 404 && !cancelled) setManifest(base);
        if (!response.ok) return;
        const delta = await response.json();
        if (!cancelled) setManifest(mergeCampusUpdates(base,delta,id,release));
      } catch { /* keep the last valid gallery */ }
      finally { busy = false; }
    }
    void load().then(refresh);
    const timer = window.setInterval(refresh, 60000);
    document.addEventListener('visibilitychange',refresh);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange',refresh);
      controller.abort();
    };
  }, [id, release, apiBase, storageKey]);

  const photos = manifest?.id === id && manifest.release === release ? manifest.photos : [];

  const count = photos.length;
  const index = Math.max(0, Math.min(position, count - 1));
  const rotating = count > 1 && !paused && !hovered && !focused && !touching && !hidden && inView;

  useEffect(() => {
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const motionChanged = () => setPaused(preference.matches);
    const visibilityChanged = () => setHidden(document.hidden);
    motionChanged();
    visibilityChanged();
    preference.addEventListener('change', motionChanged);
    document.addEventListener('visibilitychange', visibilityChanged);
    return () => {
      preference.removeEventListener('change', motionChanged);
      document.removeEventListener('visibilitychange', visibilityChanged);
    };
  }, []);

  const multiple = count > 1;
  useEffect(() => {
    const section = galleryRef.current;
    if (!section || !multiple) return;
    if (!window.IntersectionObserver) {
      setInView(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting));
    observer.observe(section);
    return () => observer.disconnect();
  }, [id, multiple]);

  useEffect(() => {
    if (!rotating) return;
    const timer = window.setTimeout(() => {
      if (!document.hidden && !lightRef.current?.open) setIndex((index + 1) % count);
    }, SLIDE_MS);
    return () => window.clearTimeout(timer);
  }, [rotating, id, index, count]);

  // Persist the current index per school so switching site language keeps position.
  useEffect(() => {
    if (!photos.length) return;
    try { sessionStorage.setItem(storageKey, String(index)); } catch { /* storage unavailable */ }
  }, [index, photos.length, storageKey]);

  // Keep the active thumb visible inside the horizontally scrollable strip.
  useEffect(() => {
    const node = thumbRefs.current[index];
    if (!node) return;
    const reduce = typeof window !== 'undefined' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    // Scrolling ancestors here steals the initial page position and deep links.
    const strip = node.parentElement;
    if (!strip || strip.scrollWidth <= strip.clientWidth) return;
    const offset = node.getBoundingClientRect().left - strip.getBoundingClientRect().left;
    strip.scrollBy({ left: offset + (node.offsetWidth - strip.clientWidth) / 2, behavior: reduce ? 'auto' : 'smooth' });
  }, [index, photos.length]);

  if (manifest == null) return null;

  // Terminal empty state: a finished discovery run that produced no publishable
  // photo. Rendered as a restrained block; no hero, no placeholder image.
  if (photos.length === 0) {
    const attempt = manifest.generatedAt && Number.isFinite(Date.parse(manifest.generatedAt))
      ? new Date(manifest.generatedAt).toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US')
      : null;
    return (
      <section id="gallery" aria-label={t.heading} className="border-t border-line py-9">
        <h2 className="text-lg font-semibold">{t.heading}</h2>
        <p className="mt-2 text-sm text-muted">{t.emptyMessage}</p>
        {attempt && <p className="mt-1 text-xs text-muted">{t.emptyAttempt}：{attempt}</p>}
      </section>
    );
  }

  const current = photos[Math.min(index, photos.length - 1)];
  const go = (next: number) => setIndex(() => (next + photos.length) % photos.length);

  function imageProps(photo: Photo) {
    if (photo.streamed) return {src:'https://cdn.knogen.com:10444/buckets/unirank-campus/'+id+'/'+photo.hash+'.webp'};
    if (id !== 'Q13371' || manifest?.preview || localOnly.has(photo.url)) return { src: photo.url };
    return {
      src: `https://cdn.knogen.com:10444/buckets/unirank-campus/Q13371/${photo.hash}.webp`,
      // Both views switch together. The local image has no error handler.
      onError: () => setLocalOnly(previous => new Set(previous).add(photo.url)),
    };
  }

  function openLight(photoIndex: number) {
    setIndex(photoIndex);
    requestAnimationFrame(() => lightRef.current?.showModal());
  }
  function closeLight() {
    lightRef.current?.close();
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'ArrowLeft') { event.preventDefault(); go(index - 1); }
    else if (event.key === 'ArrowRight') { event.preventDefault(); go(index + 1); }
    else if (event.key === 'Escape') { closeLight(); }
  }

  function onTouchStart(event: React.TouchEvent) { setTouching(true); touchStart.current = event.touches[0].clientX; }
  function onTouchEnd(event: React.TouchEvent) {
    setTouching(false);
    if (touchStart.current === null) return;
    const dx = event.changedTouches[0].clientX - touchStart.current;
    if (Math.abs(dx) > 50) go(index + (dx > 0 ? -1 : 1));
    touchStart.current = null;
  }
  function onTouchCancel() { setTouching(false); touchStart.current = null; }

  const qaBadges = qa ? [
    current.small ? qa.small : null,
    current.affiliationPending ? qa.pending : null,
  ].filter(Boolean) : [];

  return (
    <section id="gallery" ref={galleryRef} aria-label={t.heading} className="border-t border-line py-9" onKeyDown={onKeyDown}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{t.heading}</h2>
        {multiple && (
          <button type="button" onClick={() => setPaused(value => !value)}
            className="ml-auto inline-flex min-h-10 items-center gap-2 rounded-full border border-line px-3 text-xs font-medium hover:bg-white">
            <span aria-hidden="true">{paused ? '▶' : 'Ⅱ'}</span>
            {paused ? playback[locale].play : playback[locale].pause}
          </button>
        )}
        <p className="text-xs text-muted">
          {photos.length} {t.countUnit}
          {qa && ` · ${manifest?.verified ? qa.verified : manifest?.pendingReview ? `${qa.access} · ${qa.checking}` : qa.checking}`}
        </p>
      </div>

      <div onPointerEnter={event => { if (event.pointerType === 'mouse') setHovered(true); }}
        onPointerLeave={() => setHovered(false)}
        onFocus={() => setFocused(true)}
        onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false); }}>
        {/* Hero carousel */}
        <div className="relative overflow-hidden rounded-xl border border-line bg-white/60"
          onTouchStart={onTouchStart} onTouchEnd={onTouchEnd} onTouchCancel={onTouchCancel}>
          <button type="button" onClick={() => openLight(index)} aria-haspopup="dialog" className="block w-full cursor-zoom-in">
            <img key={current.hash} {...imageProps(current)} referrerPolicy="no-referrer"
              alt={altText(current, captionIndex)} decoding="async"
              className={`aspect-[16/10] w-full max-h-[68vh] object-cover ${current.low ? 'grayscale-[30%]' : ''}`} />
          </button>

          <button type="button" onClick={() => go(index - 1)} aria-label={t.prev}
            className="absolute left-3 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-ink/45 text-white backdrop-blur-sm hover:bg-ink/65">
            ‹
          </button>
          <button type="button" onClick={() => go(index + 1)} aria-label={t.next}
            className="absolute right-3 top-1/2 grid h-10 w-10 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-ink/45 text-white backdrop-blur-sm hover:bg-ink/65">
            ›
          </button>

          {/* Caption card: compact in-flow block on mobile, overlay card on desktop */}
          <div className="relative mt-3 rounded-xl bg-ink/65 px-3 py-2.5 text-white backdrop-blur-sm sm:absolute sm:bottom-3 sm:left-3 sm:right-auto sm:mt-0 sm:max-w-lg sm:px-4 sm:py-3">
            <p className="text-xs leading-5 sm:text-sm sm:leading-6">{captionFor(current, captionIndex)}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] sm:mt-2 sm:text-xs">
              {current.total !== null && (
                <span className="rounded bg-white/15 px-2 py-0.5 font-semibold">{t.score} {current.total}/100</span>
              )}
              {current.low && (
                <span className="rounded bg-accent px-2 py-0.5 font-semibold">{t.low}</span>
              )}
              {qaBadges.map(label => <span key={label} className="rounded bg-white/15 px-2 py-0.5">{label}</span>)}
              {current.rightsStatus === 'pending-rights' && (
                <span className="rounded bg-accent/80 px-2 py-0.5">{t.rightsPending}</span>
              )}
              {current.streamed ? current.credits.map(c => (
                <span key={c.source} className="break-words text-white">
                  <a className="underline" href={c.source} target="_blank" rel="noreferrer">{c.title} · {c.author}</a>
                  {' · '}<a className="underline" href={c.licenseUrl} target="_blank" rel="noreferrer">{c.license}</a> · WebP
                </span>
              )) : <a href={`/${locale}/image-credits/#${id}`} className="underline underline-offset-4 text-white/90">{t.credits}</a>}
            </div>
          </div>
        </div>

        {/* Dots + counter */}
        <div className="mt-3 flex items-center justify-center gap-3">
          <div className="flex items-center gap-1.5">
            {photos.map((photo, photoIndex) => (
              <button key={photo.hash} type="button" onClick={() => go(photoIndex)}
                aria-label={`${photoIndex + 1} / ${photos.length}`} aria-current={photoIndex === index}
                className={`h-2.5 w-2.5 rounded-full transition-colors ${photoIndex === index ? 'bg-accent' : 'bg-line hover:bg-muted'}`} />
            ))}
          </div>
          <span aria-live={rotating ? "off" : "polite"} aria-atomic="true" className="text-xs tabular-nums text-muted">{index + 1} / {photos.length}</span>
        </div>

        {/* Thumbnail strip (horizontal scroll, no wrap) */}
        <div className="mt-3 flex gap-2 overflow-x-auto pb-1" aria-label={t.thumbs}>
          {photos.map((photo, photoIndex) => (
            <button key={photo.hash} ref={el => { thumbRefs.current[photoIndex] = el; }}
              type="button" onClick={() => go(photoIndex)} aria-current={photoIndex === index}
              aria-label={altText(photo, captionIndex)}
              className={`relative h-16 w-24 shrink-0 overflow-hidden rounded-lg border-2 bg-white/60 transition-colors ${photoIndex === index ? 'border-accent' : 'border-line hover:border-muted'}`}>
              <img {...imageProps(photo)} referrerPolicy="no-referrer" alt="" loading="lazy" decoding="async"
                className={`h-full w-full object-cover ${photo.low ? 'grayscale-[30%] opacity-80' : ''}`} />
              {photo.low && <span className="absolute right-1 top-1 h-2 w-2 rounded-full bg-accent" aria-label={t.low} />}
            </button>
          ))}
        </div>

        {/* Lightbox dialog */}
        <dialog ref={lightRef} onTouchStart={onTouchStart} onTouchEnd={onTouchEnd} onTouchCancel={onTouchCancel}
          className="gallery-dialog w-[min(880px,94vw)] max-h-[92dvh] text-white" aria-labelledby="gallery-detail">
          <div className="flex items-center justify-between gap-3 px-4 py-3">
            <div className="flex items-center gap-3">
              <button type="button" onClick={() => go(index - 1)} aria-label={t.prev}
                className="grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">←</button>
              <span aria-live="polite" aria-atomic="true" className="text-sm tabular-nums">{index + 1} / {photos.length}</span>
              <button type="button" onClick={() => go(index + 1)} aria-label={t.next}
                className="grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">→</button>
            </div>
            <button type="button" onClick={closeLight} aria-label={t.close}
              className="grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">✕</button>
          </div>
          <img key={current.hash} {...imageProps(current)} referrerPolicy="no-referrer" alt={altText(current, captionIndex)}
            className="max-h-[62dvh] w-full object-contain" />
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <p id="gallery-detail" className="min-w-0 text-sm leading-7">{captionFor(current, captionIndex)}</p>
            <div className="flex flex-wrap items-center gap-4 text-xs text-white/80">
              {current.parts?.map((value, part) => (
                <span key={PART_LABELS[part]}>{t[PART_LABELS[part]]} <b className="text-white">{value}</b>/{PART_LIMITS[part]}</span>
              ))}
              {current.total !== null && <span className="text-white">{t.score} {current.total}/100</span>}
              {current.low && <span className="text-accent">{t.low}</span>}
            </div>
          </div>
        </dialog>
      </div>
    </section>
  );
}
