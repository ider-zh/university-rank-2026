import CampusPhoto from './CampusPhoto';
import { campusDisplay } from '../lib/campus-display.mjs';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { mergeCampusUpdates, readManifest, captionFor } from '../lib/campus.mjs';
import { nearbyCredit } from '../lib/nearby-credits.mjs';
import { Images } from 'lucide-react';
import type { Locale } from '../lib/catalog-types';

type Photo = {
  streamed?: boolean;
  hash: string;
  width: number;
  height: number;
  url: string;
  caption: (string | null)[];
};
type Manifest = { preview?: boolean; release: string; id: string; photos: Photo[] };

const playback = {
  zh: {pause: '暂停轮播', play: '播放轮播'},
  en: {pause: 'Pause slideshow', play: 'Play slideshow'},
  ja: {pause: 'スライドショーを一時停止', play: 'スライドショーを再生'},
};
const SLIDE_MS = 6000;

const labels = {
  zh: {heading:'校园相册', thumbs:'缩略图', credits:'图片来源与授权', prev:'上一张', next:'下一张', close:'关闭', countUnit:'张'},
  en: {heading:'Campus gallery', thumbs:'Thumbnails', credits:'Image credits and licenses', prev:'Previous', next:'Next', close:'Close', countUnit:'photos'},
  ja: {heading:'キャンパス写真', thumbs:'サムネイル', credits:'画像の出典とライセンス', prev:'前へ', next:'次へ', close:'閉じる', countUnit:'枚'},
};

type GalleryProps = {id: string; locale: Locale | 'ja'; release: string};

export default function SchoolGallery(props: GalleryProps) {
  return <Album key={props.id + ':' + props.release} {...props} />;
}

function Album({ id, locale, release }: GalleryProps) {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [localOnly, setLocalOnly] = useState<Set<string>>(() => new Set());
  const storageKey = `unirank-gallery:index:${id}`;
  const [position, setIndex] = useState(() => {
    // The stored position may be in a later update, beyond the static album.
    try {
      const stored = Number(sessionStorage.getItem(storageKey));
      return Number.isSafeInteger(stored) && stored >= 0 ? stored : 0;
    } catch { return 0; }
  });
  const [paused, setPaused] = useState(false);
  const [reduced, setReduced] = useState(true);
  const [lightOpen, setLightOpen] = useState(false);
  const [loaded, setLoaded] = useState('');
  const [failed, setFailed] = useState<Set<string>>(() => new Set());
  const progress = useRef<HTMLSpanElement>(null);
  const elapsed = useRef(0);
  const [keyboardFocus, setKeyboardFocus] = useState(false);
  const [touching, setTouching] = useState(false);
  const [hidden, setHidden] = useState(true);
  const [inView, setInView] = useState(false);
  const galleryRef = useRef<HTMLElement>(null);
  const pendingFocus = useRef<{ node: HTMLElement; next?: HTMLElement } | null>(null);
  const frameRef = useRef<HTMLDivElement>(null);
  const arrowRef = useRef<HTMLButtonElement>(null);
  const nextRef = useRef<HTMLButtonElement>(null);
  const lightPrevRef = useRef<HTMLButtonElement>(null);
  const lightNextRef = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const closeButton = useRef<HTMLButtonElement>(null);
  const lightStrip = useRef<HTMLDivElement>(null);
  const captionProbe = useRef<HTMLDivElement>(null);
  const [captionBelow, setCaptionBelow] = useState(false);
  const lightRef = useRef<HTMLDialogElement>(null);
  const lightBody = useRef<HTMLDivElement>(null);
  const touchStart = useRef<{x:number; y:number} | null>(null);
  const thumbRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const t = labels[locale];
  const captionIndex = locale === 'zh' ? 0 : locale === 'ja' ? 2 : 1;
  const apiBase = import.meta.env.PUBLIC_CAMPUS_API_BASE ?? '';

  // Capture only for asynchronous replacement or removal, never for a
  // carousel advance. A school change unmounts this Album and its snapshot.
  function rememberFocus() {
    const gallery = galleryRef.current;
    const node = document.activeElement;
    pendingFocus.current = null;
    if (!gallery || !(node instanceof HTMLElement) || !gallery.contains(node)) return;
    const headings = gallery.closest('main')?.querySelectorAll<HTMLElement>('h2') ?? [];
    const next = Array.from(headings).find(h => !gallery.contains(h) &&
      (gallery.compareDocumentPosition(h) & Node.DOCUMENT_POSITION_FOLLOWING));
    pendingFocus.current = { node, next };
  }

  useLayoutEffect(() => {
    const previous = pendingFocus.current;
    pendingFocus.current = null;
    const dialog = lightRef.current;
    if (!galleryRef.current) setLightOpen(false);
    if (!previous || previous.node.isConnected || !document.hasFocus() ||
        (document.activeElement !== document.body && document.activeElement !== dialog)) return;
    const target = dialog?.open
      ? lightNextRef.current ?? dialog.querySelector('button')
      : nextRef.current ?? frameRef.current?.querySelector('button');
    if (target) {
      target.focus({preventScroll: true});
    } else if (previous.next?.isConnected) {
      // The entire album vanished. Continue at the next school section.
      const heading = previous.next;
      if (!heading.hasAttribute('tabindex')) {
        heading.tabIndex = -1;
        heading.addEventListener('blur', () => heading.removeAttribute('tabindex'), {once:true});
      }
      heading.focus();
    }
  }, [manifest, failed]);

  useEffect(() => {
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
          const response = await fetch(url, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10000)]), credentials: 'omit' });
          const value = await readManifest(response, id, release, import.meta.env.DEV);
          if (cancelled) return;
          if (value) {
            base = value;
            setManifest(value);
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
        if (response.status === 404 && !cancelled) {
          rememberFocus();
          setManifest(base);
        }
        if (!response.ok) return;
        const delta = await response.json();
        if (!cancelled) {
          rememberFocus();
          setManifest(mergeCampusUpdates(base,delta,id,release));
        }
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
  }, [id, release, apiBase]);

  const photos = manifest?.photos.filter(photo => !failed.has(photo.hash) && campusDisplay(id, photo.hash) !== 'omit') ?? [];

  const count = photos.length;
  const index = Math.max(0, Math.min(position, count - 1));
  const current = photos[index];
  const stopped = paused || reduced || keyboardFocus;
  const rotating = count > 1 && loaded === current.hash && !stopped && !lightOpen && !touching && !hidden && inView;

  useEffect(() => {
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)');
    const motionChanged = () => setReduced(preference.matches);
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

  useLayoutEffect(() => {
    if (lightOpen && lightBody.current) lightBody.current.scrollTop = 0;
  }, [lightOpen, current?.hash]);
  useEffect(() => {
    const strip = lightStrip.current;
    if (!lightOpen || !strip) return;
    const reveal = () => {
      const thumb = strip.querySelector<HTMLButtonElement>('[aria-current=true]');
      if (!thumb || !strip.clientWidth) return;
      const offset = thumb.getBoundingClientRect().left - strip.getBoundingClientRect().left;
      strip.scrollLeft += offset + (thumb.offsetWidth - strip.clientWidth) / 2;
      if (strip.contains(document.activeElement)) thumb.focus({preventScroll:true});
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(strip);
    return () => observer.disconnect();
  }, [lightOpen, index, count]);

  const multiple = count > 1;
  // Measure the overlay hit box, including its gradient padding. Neither the
  // frame nor the probe changes size when the visible caption moves below.
  useLayoutEffect(() => {
    const frame = frameRef.current, arrow = arrowRef.current, probe = captionProbe.current;
    if (!frame || !arrow || !probe) { setCaptionBelow(false); return; }
    const measure = () => setCaptionBelow(probe.offsetHeight > (frame.clientHeight - arrow.offsetHeight) / 2);
    if (typeof ResizeObserver === 'undefined') {
      setCaptionBelow(true);
      return;
    }
    measure();
    const observer = new ResizeObserver(measure);
    for (const el of [frame, arrow, probe]) observer.observe(el);
    return () => observer.disconnect();
  }, [multiple]);
  useEffect(() => {
    const section = galleryRef.current;
    setInView(false);
    if (!section || !multiple) return;
    if (!window.IntersectionObserver) {
      setInView(true);
      return;
    }
    const observer = new IntersectionObserver(([entry]) => setInView(entry.isIntersecting));
    observer.observe(section);
    return () => observer.disconnect();
  }, [id, multiple]);

  // A fragment can arrive before the async manifest mounts the section.
  const hasPhotos = count > 0;
  useEffect(() => {
    if (hasPhotos && location.hash === '#gallery') galleryRef.current?.scrollIntoView({behavior:'instant'});
  }, [hasPhotos]);

  // One clock drives both the current segment and the advance. A stopped
  // frame keeps its elapsed time, even across tab switches and album updates.
  useEffect(() => {
    elapsed.current = 0;
    if (progress.current) progress.current.style.transform = 'scaleX(0)';
  }, [current?.hash, multiple]);

  useEffect(() => {
    if (!rotating) return;
    const start = performance.now() - elapsed.current;
    let frame: number;
    function tick() {
      if (document.hidden || lightRef.current?.open) return;
      elapsed.current = Math.min(SLIDE_MS, performance.now() - start);
      if (progress.current) progress.current.style.transform = `scaleX(${elapsed.current / SLIDE_MS})`;
      if (elapsed.current >= SLIDE_MS) {
        setIndex((index + 1) % count);
      } else {
        frame = requestAnimationFrame(tick);
      }
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [rotating, current?.hash, index, count]);

  // Persist the current index per school so switching site language keeps position.
  useEffect(() => {
    if (!photos.length || position !== index) return;
    try { sessionStorage.setItem(storageKey, String(index)); } catch { /* storage unavailable */ }
  }, [index, position, photos.length, storageKey]);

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

  if (!current) return null;
  const overlayLayout = 'gap-x-6 gap-y-1 sm:flex sm:flex-wrap sm:items-baseline sm:justify-between sm:px-6 sm:pb-5 sm:pt-12';
  const credits = photos.map(photo => nearbyCredit(id, photo.hash, locale));
  const credit = credits[index];
  // A single grid cell sizes to this album's longest credit at the current
  // width and language. Only the visible work gets links or accessible text.
  const creditLine = credits.some(Boolean) && (
    <div className="grid px-4 py-1 text-sm leading-6 wrap-anywhere">
      {credits.map(item => item && item !== credit && (
        <span key={item.hash} aria-hidden="true" className="invisible col-start-1 row-start-1">
          {item.author}{item.license && <> · {item.license}</>}
        </span>
      ))}
      {credit && <p data-photo-credit className="col-start-1 row-start-1">
        <a href={credit.source} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.author}</a>
        {credit.license && <> · <a href={credit.licenseUrl} target="_blank" rel="noreferrer"
          className="underline underline-offset-4">{credit.license}</a></>}
      </p>}
    </div>
  );
  const go = (next: number) => setIndex((next + count) % count);

  useEffect(() => {
    const button = closeButton.current;
    if (!lightOpen || !button) return;
    let touch: number | undefined;
    const begin = (event: TouchEvent) => {
      touch = event.touches.length === 1 ? event.touches[0].identifier : undefined;
      if (touch !== undefined && event.cancelable) event.preventDefault();
    };
    const finish = (event: TouchEvent) => {
      const point = event.changedTouches[0];
      if (!point || point.identifier !== touch) return;
      touch = undefined;
      if (event.cancelable) event.preventDefault();
      const box = button.getBoundingClientRect();
      if (!event.touches.length && point.clientX >= box.left && point.clientX <= box.right
        && point.clientY >= box.top && point.clientY <= box.bottom) lightRef.current?.close();
    };
    button.addEventListener('touchstart', begin, {passive:false});
    button.addEventListener('touchend', finish, {passive:false});
    return () => {
      button.removeEventListener('touchstart', begin);
      button.removeEventListener('touchend', finish);
    };
  }, [lightOpen]);

  function imageProps(photo: Photo) {
    const cdn = photo.streamed || (id === 'Q13371' && !manifest?.preview && !localOnly.has(photo.url));
    return {
      src: cdn ? `https://cdn.knogen.com:10444/buckets/unirank-campus/${id}/${photo.hash}.webp` : photo.url,
      onError: () => {
        if (cdn && !photo.streamed) setLocalOnly(previous => new Set(previous).add(photo.url));
        else {
          rememberFocus();
          setFailed(previous => new Set(previous).add(photo.hash));
        }
      },
    };
  }

  function openLight() {
    lightRef.current?.showModal();
    setLightOpen(true);
  }
  function closeLight() {
    lightRef.current?.close();
  }

  function onKeyDown(event: React.KeyboardEvent) {
    const step = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
    if (!multiple || !step) return;
    event.preventDefault();
    // A credit link can disappear on the next slide. Move focus while it
    // still belongs to this gallery, keeping the dialog's focus trap intact.
    if (event.target instanceof HTMLAnchorElement && event.target.closest('[data-photo-credit]')) {
      const button = lightRef.current?.open
        ? (step < 0 ? lightPrevRef : lightNextRef)
        : (step < 0 ? arrowRef : nextRef);
      button.current?.focus({ preventScroll: true });
    }
    go(index + step);
  }

  function onTouchStart(event: React.TouchEvent) {
    if (!multiple) return;
    setTouching(true);
    const point = event.touches[0];
    touchStart.current = event.touches.length === 1 ? {x:point.clientX, y:point.clientY} : null;
  }
  function onTouchEnd(event: React.TouchEvent) {
    const start = touchStart.current;
    onTouchCancel();
    if (!start) return;
    const dx = event.changedTouches[0].clientX - start.x;
    const dy = event.changedTouches[0].clientY - start.y;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) {
      go(index + (dx > 0 ? -1 : 1));
    }
  }
  function onTouchCancel() { setTouching(false); touchStart.current = null; }

  return (
    <section id="gallery" data-school-section={t.heading} ref={galleryRef} aria-label={t.heading} className="border-t border-line py-9" onKeyDown={onKeyDown}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setKeyboardFocus(false); }}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold"><Images className="school-icon" aria-hidden="true" />{t.heading}</h2>
        {multiple && (
          <button type="button" onClick={() => { setPaused(!stopped); setReduced(false); setKeyboardFocus(false); }}
            className="ml-auto inline-grid min-h-10 min-w-0 max-w-full grid-cols-[1em_minmax(0,1fr)] items-center gap-2 rounded-full border border-line px-3 text-xs font-medium hover:bg-surface">
            <span aria-hidden="true">{stopped ? '▶' : 'Ⅱ'}</span>
            <span aria-hidden="true" data-label={playback[locale].pause}
              className="invisible col-start-2 row-start-1 min-w-0 wrap-anywhere after:content-[attr(data-label)]" />
            <span className="col-start-2 row-start-1 min-w-0 wrap-anywhere">
              {stopped ? playback[locale].play : playback[locale].pause}
            </span>
          </button>
        )}
        {multiple && <p className="hidden text-xs text-muted sm:block">{count} {t.countUnit}</p>}
      </div>

      <div onFocus={event => setKeyboardFocus(event.target.matches(':focus-visible'))}
        onPointerDown={() => setKeyboardFocus(false)}>
        <div className="relative overflow-hidden rounded-xl border border-line bg-night">
          <div ref={frameRef} className="relative touch-pan-y touch-pinch-zoom"
            onTouchStart={onTouchStart} onTouchEnd={onTouchEnd} onTouchCancel={onTouchCancel}>
            <button ref={opener} type="button" onClick={openLight} aria-haspopup="dialog" className="block w-full cursor-zoom-in">
              <CampusPhoto school={id} digest={current.hash} frame="main" key={current.hash} {...imageProps(current)} referrerPolicy="no-referrer"
                onLoad={() => setLoaded(current.hash)} alt={captionFor(current, captionIndex)} decoding="async"
                className="aspect-[16/10] w-full max-h-[65vh] object-cover" />
            </button>
            {multiple && <>
              <button ref={arrowRef} type="button" onClick={() => go(index - 1)} aria-label={t.prev}
                className="absolute left-3 top-1/2 grid size-11 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-night/75 text-2xl text-white backdrop-blur-sm hover:bg-night/90">
                ‹
              </button>
              <button ref={nextRef} type="button" onClick={() => go(index + 1)} aria-label={t.next}
                className="absolute right-3 top-1/2 grid size-11 -translate-y-1/2 place-items-center rounded-full border border-white/40 bg-night/75 text-2xl text-white backdrop-blur-sm hover:bg-night/90">
                ›
              </button>
              <div ref={captionProbe} aria-hidden="true" className="invisible absolute hidden sm:inset-x-0 sm:block" style={{top: 0}}>
                <div className="grid">
                  {photos.map(photo => (
                    <div key={photo.hash} className={`col-start-1 row-start-1 min-w-0 ${overlayLayout}`}>
                      <span className="min-w-0 text-sm leading-6 wrap-anywhere">{captionFor(photo, captionIndex)}</span>
                      <span className="text-xs">{t.credits}</span>
                    </div>
                  ))}
                </div>
              </div>
            </>}
          </div>
          {/* On narrow screens the caption can be several lines tall. */}
          {creditLine && <div className={captionBelow ? 'text-white' : 'text-white sm:hidden'}>{creditLine}</div>}
          <div className={`grid px-4 py-3 text-white ${captionBelow ? 'gap-x-6 gap-y-1' : `${overlayLayout} sm:absolute sm:inset-x-0 sm:bottom-0 sm:bg-gradient-to-t sm:from-black/85 sm:to-transparent`}`}>
            {/* Size the mobile caption to the longest slide so the controls stay put. */}
            <div className="grid min-w-0 text-sm leading-6 wrap-anywhere">
              {photos.map(photo => (
                <p key={photo.hash} className={`col-start-1 row-start-1 ${photo === current ? '' : captionBelow ? 'invisible' : 'invisible sm:hidden'}`}>
                  {captionFor(photo, captionIndex)}
                </p>
              ))}
            </div>
            <a href={`/${locale}/image-credits/#${id}`}
              className="justify-self-start text-xs underline underline-offset-4">{t.credits}</a>
          </div>
        </div>
        {!captionBelow && creditLine && <div className="hidden sm:block">{creditLine}</div>}

        {multiple && <>
          <div className="mt-1 flex items-center gap-3">
            <div className="flex min-w-0 flex-1 gap-1">
              {photos.map((photo, photoIndex) => (
                <button key={photo.hash} type="button" onClick={() => go(photoIndex)}
                  aria-label={`${photoIndex + 1} / ${count}`} aria-current={photoIndex === index}
                  className="group flex h-10 min-w-0 flex-1 items-center aria-[current=true]:grow-3">
                  <span className={`block h-1.5 w-full overflow-hidden rounded-full group-hover:bg-muted/50 ${photoIndex < index ? 'bg-ink/60' : photoIndex === index ? 'bg-accent/25' : 'bg-line'}`}>
                    {photoIndex === index && <span ref={progress} data-progress aria-hidden="true"
                      className="block h-full origin-left bg-accent" style={{transform:'scaleX(0)'}} />}
                  </span>
                </button>
              ))}
            </div>
            <span aria-live={rotating ? "off" : "polite"} aria-atomic="true" className="text-xs tabular-nums text-muted">{index + 1} / {count}</span>
          </div>

          {/* Thumbnail strip (horizontal scroll, no wrap) */}
          <div className="flex gap-2 overflow-x-auto pb-1" aria-label={t.thumbs}>
            {photos.map((photo, photoIndex) => (
              <button key={photo.hash} ref={el => { thumbRefs.current[photoIndex] = el; }}
                type="button" onClick={() => go(photoIndex)} aria-current={photoIndex === index}
                aria-label={captionFor(photo, captionIndex)}
                className={`relative h-16 w-24 shrink-0 overflow-hidden rounded-lg border-2 bg-white/60 transition-colors ${photoIndex === index ? 'border-accent' : 'border-line hover:border-muted'}`}>
                <CampusPhoto school={id} digest={photo.hash} frame="thumb" {...imageProps(photo)} referrerPolicy="no-referrer" alt="" loading="lazy" decoding="async"
                  className="h-full w-full object-cover" />
              </button>
            ))}
          </div>
        </>}

        {/* Lightbox dialog */}
        <dialog ref={lightRef} onClose={() => {
            setLightOpen(false);
            opener.current?.focus({preventScroll:true});
          }}
          className="gallery-dialog w-[min(880px,94vw)] max-h-[92dvh] text-white" aria-labelledby="gallery-detail">
          <div className="flex max-h-[92dvh] flex-col">
            <div className="flex shrink-0 items-center justify-between gap-3 px-4 py-3">
              {multiple && <div className="flex items-center gap-3">
                <button ref={lightPrevRef} type="button" onClick={() => go(index - 1)} aria-label={t.prev}
                  className="grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">←</button>
                <span aria-live="polite" aria-atomic="true" className="text-sm tabular-nums">{index + 1} / {photos.length}</span>
                <button ref={lightNextRef} type="button" onClick={() => go(index + 1)} aria-label={t.next}
                  className="grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">→</button>
              </div>}
              <button ref={closeButton} type="button" onClick={closeLight} aria-label={t.close}
                className="ml-auto grid h-10 w-10 place-items-center rounded-full border border-white/30 hover:bg-white/10">✕</button>
            </div>
            {multiple && lightOpen && (
              <div className="light-thumbnails" ref={lightStrip} role="group" aria-label={t.thumbs}>
                {photos.map((photo, i) => (
                  <button key={photo.hash} type="button" onClick={() => go(i)} aria-current={i === index}
                    tabIndex={i === index ? 0 : -1} aria-label={`${i + 1} / ${count} · ${captionFor(photo, captionIndex)}`}>
                    <CampusPhoto school={id} digest={photo.hash} frame="thumb" {...imageProps(photo)}
                      referrerPolicy="no-referrer" alt="" loading="lazy" decoding="async" />
                  </button>
                ))}
              </div>
            )}
            <div ref={lightBody} className="overflow-y-auto">
              <CampusPhoto school={id} digest={current.hash} frame="dialog" key={current.hash} {...imageProps(current)} referrerPolicy="no-referrer" alt={captionFor(current, captionIndex)}
                style={creditLine ? { aspectRatio: Math.min(...photos.map(p => p.width / p.height)) } : undefined}
                className="max-h-[62dvh] w-full object-contain" />
              {creditLine}
              <div className={creditLine ? 'grid px-4 py-3 text-sm leading-7 wrap-anywhere' : 'flex flex-wrap items-center justify-between gap-3 px-4 py-3'}>
                {creditLine && photos.map(photo => photo !== current && (
                  <span key={photo.hash} aria-hidden="true" className="invisible col-start-1 row-start-1">
                    {captionFor(photo, captionIndex)}
                  </span>
                ))}
                <p id="gallery-detail" className={creditLine ? 'col-start-1 row-start-1' : 'min-w-0 text-sm leading-7'}>{captionFor(current, captionIndex)}</p>
              </div>
            </div>
          </div>
        </dialog>
      </div>
    </section>
  );
}
