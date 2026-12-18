import { useEffect, useRef, useState } from 'react';
import type { Locale } from '../lib/catalog-types';

type Credit = {
  author: string;
  title: string;
  license: string;
  licenseUrl: string;
  source: string;
};
type Photo = {
  hash: string;
  url: string;
  width: number;
  height: number;
  caption: [string, string, string];
  parts: number[] | null;
  total: number | null;
  low: boolean;
  small: boolean;
  credits: Credit[];
};
type Manifest = { schemaVersion: number; release: string; id: string; photos: Photo[] };
type GalleryLang = 'zh' | 'en' | 'ja';

const PART_LABELS = ['subject', 'quality', 'composition', 'diversity'] as const;
const PART_LIMITS = [35, 30, 20, 15];

const labels: Record<GalleryLang, {
  heading: string; score: string; credits: string; prev: string; next: string; close: string;
  subject: string; quality: string; composition: string; diversity: string; langs: Record<GalleryLang, string>;
}> = {
  zh: {
    heading: '校园相册', score: '评分', credits: '图片来源与授权', prev: '上一张', next: '下一张', close: '关闭',
    subject: '主题', quality: '技术', composition: '构图', diversity: '多样性',
    langs: { zh: '中文', en: 'English', ja: '日本語' },
  },
  en: {
    heading: 'Campus gallery', score: 'Score', credits: 'Image credits and licenses', prev: 'Previous', next: 'Next', close: 'Close',
    subject: 'Subject', quality: 'Quality', composition: 'Composition', diversity: 'Diversity',
    langs: { zh: '中文', en: 'English', ja: '日本語' },
  },
  ja: {
    heading: 'キャンパスギャラリー', score: '点数', credits: '画像の出典・ライセンス', prev: '前へ', next: '次へ', close: '閉じる',
    subject: '主題', quality: '画質', composition: '構図', diversity: '多様性',
    langs: { zh: '中文', en: 'English', ja: '日本語' },
  },
};

function validManifest(value: unknown, id: string, release: string): value is Manifest {
  if (!value || typeof value !== 'object') return false;
  const m = value as Partial<Manifest>;
  return m.schemaVersion === 1 && m.release === release && m.id === id && Array.isArray(m.photos);
}

function scoreText(photo: Photo, t: (typeof labels)[GalleryLang]) {
  return photo.total === null ? '' : `${t.score} ${photo.total}/100`;
}

function altText(photo: Photo, lang: GalleryLang) {
  const index = lang === 'zh' ? 0 : lang === 'en' ? 1 : 2;
  const caption = photo.caption[index] ?? photo.caption[1];
  return photo.total === null ? caption : `${caption} · ${photo.total}/100`;
}

export default function SchoolGallery({ id, locale, release }: {
  id: string; locale: Locale; release: string;
}) {
  const [lang, setLang] = useState<GalleryLang>(locale === 'zh' ? 'zh' : 'en');
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [index, setIndex] = useState(0);
  const lightRef = useRef<HTMLDialogElement>(null);
  const t = labels[lang];
  const captionIndex = lang === 'zh' ? 0 : lang === 'en' ? 1 : 2;

  useEffect(() => {
    setManifest(null);
    setIndex(0);
    if (!/^Q[1-9]\d*$/.test(id)) return;
    const controller = new AbortController();
    fetch(`/media/${release}/campus/${id}.json`, { signal: controller.signal, credentials: 'omit' })
      .then(async (response) => {
        if (!response.ok) throw new Error('missing');
        return response.json();
      })
      .then((value) => {
        if (!controller.signal.aborted && validManifest(value, id, release)) setManifest(value);
      })
      .catch(() => { /* No gallery yet: profile and news stay intact. */ });
    return () => controller.abort();
  }, [id, release]);

  const photos = manifest?.photos ?? [];
  if (!photos.length) return null;

  const current = photos[Math.min(index, photos.length - 1)];
  const go = (next: number) => setIndex(() => (next + photos.length) % photos.length);

  function openLight(photoIndex: number) {
    setIndex(photoIndex);
    requestAnimationFrame(() => lightRef.current?.showModal());
  }
  function closeLight() {
    lightRef.current?.close();
  }

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === 'ArrowLeft') { event.preventDefault(); go(index - 1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); go(index + 1); }
    if (event.key === 'Escape') closeLight();
  }

  let touchStart: number | null = null;
  function onTouchStart(event: React.TouchEvent) { touchStart = event.touches[0].clientX; }
  function onTouchEnd(event: React.TouchEvent) {
    if (touchStart === null) return;
    const dx = event.changedTouches[0].clientX - touchStart;
    if (Math.abs(dx) > 50) go(index + (dx > 0 ? -1 : 1));
    touchStart = null;
  }

  return (
    <section id="gallery" className="border-t border-line py-9" aria-label={t.heading}>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{t.heading}</h2>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-full border border-line p-0.5" role="group" aria-label={t.heading}>
            {(Object.keys(labels) as GalleryLang[]).map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setLang(code)}
                aria-pressed={lang === code}
                className={`rounded-full px-2.5 py-1 text-xs ${lang === code ? 'bg-ink text-white' : 'text-muted'}`}
              >
                {t.langs[code]}
              </button>
            ))}
          </div>
          <p className="text-xs text-muted">{photos.length}</p>
        </div>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5">
        {photos.map((photo, photoIndex) => (
          <button
            key={photo.hash}
            type="button"
            onClick={() => openLight(photoIndex)}
            aria-label={altText(photo, lang)}
            className="group relative aspect-[4/3] overflow-hidden rounded-lg border border-line bg-white/60"
          >
            <img
              src={photo.url}
              alt={altText(photo, lang)}
              loading="lazy"
              decoding="async"
              className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-105"
            />
            {photo.total !== null && (
              <span className="absolute right-2 top-2 rounded bg-ink/85 px-2 py-1 text-xs font-semibold text-white">
                {photo.total}/100
              </span>
            )}
          </button>
        ))}
      </div>

      <dialog ref={lightRef} onKeyDown={onKeyDown} onTouchStart={onTouchStart} onTouchEnd={onTouchEnd}
        className="gallery-dialog w-[min(880px,94vw)] max-h-[92dvh] text-white" aria-labelledby="gallery-detail">
        <div className="flex items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => go(index - 1)} aria-label={t.prev}
              className="grid h-9 w-9 place-items-center rounded-full border border-white/30 hover:bg-white/10">←</button>
            <span className="text-sm tabular-nums">{index + 1} / {photos.length}</span>
            <button type="button" onClick={() => go(index + 1)} aria-label={t.next}
              className="grid h-9 w-9 place-items-center rounded-full border border-white/30 hover:bg-white/10">→</button>
          </div>
          <button type="button" onClick={closeLight} aria-label={t.close}
            className="grid h-9 w-9 place-items-center rounded-full border border-white/30 hover:bg-white/10">✕</button>
        </div>
        <img src={current.url} alt={altText(current, lang)}
          className="max-h-[62dvh] w-full object-contain" />
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <p className="min-w-0 text-sm leading-7">{current.caption[captionIndex]}</p>
          <div className="flex flex-wrap items-center gap-4 text-xs text-white/80">
            {current.parts?.map((value, part) => (
              <span key={PART_LABELS[part]}>{t[PART_LABELS[part]]} <b className="text-white">{value}</b>/{PART_LIMITS[part]}</span>
            ))}
            {current.total !== null && <span className="text-white">{scoreText(current, t)}</span>}
          </div>
        </div>
      </dialog>

      <p className="mt-5 text-xs text-muted">
        <a href={`/${locale}/image-credits#${id}`} className="underline underline-offset-4">{t.credits}</a>
      </p>
    </section>
  );
}
