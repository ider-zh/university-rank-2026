// Locale routing helpers shared by Astro shells and browser islands.
// The same page exists under /zh, /en and /ja; switching language must keep
// the selected school, province, filters, hash and other query context.

export const SITE_LOCALES = ['zh', 'en', 'ja'];
const LOCALE_PREFIX = /^\/(zh|en|ja)(?=\/|$)/;

export function localePath(pathname, targetLocale) {
  if (!SITE_LOCALES.includes(targetLocale)) throw new Error(`unsupported locale: ${targetLocale}`);
  const path = typeof pathname === 'string' && pathname.startsWith('/') ? pathname : '/';
  const rest = path.replace(LOCALE_PREFIX, '') || '/';
  return `/${targetLocale}${rest === '/' ? '/' : rest.startsWith('/') ? rest : `/${rest}`}`;
}

export function localeHref(pathname, targetLocale, locationLike) {
  const path = localePath(pathname, targetLocale);
  if (!locationLike) return path;
  const search = typeof locationLike.search === 'string' ? locationLike.search : '';
  const hash = typeof locationLike.hash === 'string' ? locationLike.hash : '';
  return `${path}${search}${hash}`;
}

// Installed once by the server-rendered shell. A click-time copy is important
// because React islands can replaceState() filters after the links were first
// rendered; mutating one anchor at render time loses later query changes.
export function installLocaleSwitchContext(doc = globalThis.document, win = globalThis.window) {
  if (!doc || !doc.addEventListener || doc.__unirankLocaleSwitchInstalled) return;
  Object.defineProperty(doc, '__unirankLocaleSwitchInstalled', { value: true });
  const sync = (anchor) => {
    if (!win?.location || anchor?.getAttribute?.('data-locale-switch') == null) return;
    try {
      const url = new URL(anchor.href, win.location.origin);
      url.search = win.location.search;
      url.hash = win.location.hash;
      anchor.setAttribute('href', `${url.pathname}${url.search}${url.hash}`);
    } catch {
      /* Keep the server-rendered path if the browser URL is unusual. */
    }
  };
  const syncAll = () => doc.querySelectorAll('a[data-locale-switch]').forEach(sync);
  const syncTarget = (event) => {
    const anchor = event.target?.closest?.('a[data-locale-switch]');
    if (anchor) sync(anchor);
  };
  for (const event of ['click', 'auxclick', 'contextmenu', 'focusin']) doc.addEventListener(event, syncTarget, true);
  if (win) {
    win.addEventListener('unirank:locationchange', syncAll);
    win.addEventListener('popstate', syncAll);
    win.addEventListener('hashchange', syncAll);
  }
  syncAll();
}

export function localizedName(names, locale) {
  return names?.[locale]?.trim() || names?.en?.trim() || '';
}

export const siteCopy = {
  zh: {
    skip: '跳到内容',
    navLabel: '主导航',
    homeLabel: 'UniRank 首页',
    edition: '2026 · 大学排名',
    rankings: '浏览榜单',
    footer: 'UniRank · 探索大学，发现更多可能。',
    credits: '图片来源与授权',
    languageLabel: '切换语言',
    languageNames: { zh: '中文', en: 'English', ja: '日本語' },
  },
  en: {
    skip: 'Skip to content',
    navLabel: 'Main navigation',
    homeLabel: 'UniRank home',
    edition: '2026 · RANKINGS',
    rankings: 'Rankings',
    footer: 'UniRank · Discover universities. Explore possibilities.',
    credits: 'Image credits & licenses',
    languageLabel: 'Change language',
    languageNames: { zh: '中文', en: 'English', ja: '日本語' },
  },
  ja: {
    skip: '本文へ',
    navLabel: 'ナビゲーション',
    homeLabel: 'UniRank ホーム',
    edition: '2026 · 大学ランキング',
    rankings: 'ランキング',
    footer: 'UniRank · 大学を探し、可能性を広げよう。',
    credits: '画像のクレジットとライセンス',
    languageLabel: '言語を切り替え',
    languageNames: { zh: '中文', en: 'English', ja: '日本語' },
  },
};

export function copyForLocale(locale) {
  return siteCopy[locale] || siteCopy.en;
}
