// Gaokao is a China-mainland-only, Chinese-language dataset. Every entry
// point and data request goes through this gate so English/Japanese routes,
// non-mainland schools and unmapped QIDs never mount the module.
export const GAOKAO_MAINLAND_CODE = 'CN';

/** @param {{locale?: string, countryCode?: string | null, mapped?: boolean}} options */
export function gaokaoAllowed({ locale, countryCode = GAOKAO_MAINLAND_CODE, mapped = true } = {}) {
  return locale === 'zh' && countryCode === GAOKAO_MAINLAND_CODE && mapped !== false;
}

export function provinceId(value) {
  if (value === null || value === undefined) return '';
  const id = String(value).trim();
  return /^\d+$/.test(id) ? id : '';
}

export function validProvinceChoice(id, choices = []) {
  const normalized = provinceId(id);
  return normalized && choices.some((p) => String(p.id) === normalized) ? normalized : '';
}

// Resolution order agreed for issue #173 follow-up:
// explicit URL choice -> remembered manual choice -> gateway/IP geo -> selector.
// An empty ?province= is an explicit reset and must not be overridden.
/** @param {{urlPresent?: boolean, urlId?: string, storedId?: string, geoId?: string | null, choices?: {id: string | number}[]}} options */
export function resolveProvinceId({ urlPresent, urlId, storedId, geoId, choices = [] } = {}) {
  if (urlPresent) {
    if (urlId === '') return { id: '', source: 'url-reset' };
    const fromUrl = validProvinceChoice(urlId, choices);
    if (fromUrl) return { id: fromUrl, source: 'url' };
  }
  const stored = validProvinceChoice(storedId, choices);
  if (stored) return { id: stored, source: 'memory' };
  const geo = validProvinceChoice(geoId, choices);
  if (geo) return { id: geo, source: 'geo' };
  return { id: '', source: 'selector' };
}

const PROVINCE_KEY = 'unirank.gaokao.provinceId';

export function readRememberedProvince(storage) {
  try {
    const store = storage ?? (typeof localStorage === 'undefined' ? undefined : localStorage);
    return store ? provinceId(store.getItem(PROVINCE_KEY)) : '';
  } catch {
    return '';
  }
}

export function rememberProvince(id, storage) {
  const normalized = provinceId(id);
  try {
    const store = storage ?? (typeof localStorage === 'undefined' ? undefined : localStorage);
    if (!store) return;
    if (normalized) store.setItem(PROVINCE_KEY, normalized);
    else store.removeItem(PROVINCE_KEY);
  } catch {
    // Private mode / disabled storage: selection still works for this page view.
  }
}

// The geo endpoint never persists the visitor IP and is same-origin by
// default. Fail closed to the manual selector instead of blocking scores.
export async function fetchGeoProvince(apiBase = '', { timeoutMs = 4000, fetchImpl } = {}) {
  const run = fetchImpl ?? fetch;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const response = await run(`${apiBase}/api/v1/geo/province`, {
      signal: controller.signal,
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });
    clearTimeout(timer);
    if (!response.ok) return null;
    const body = await response.json();
    return body && body.provinceId != null ? provinceId(body.provinceId) : null;
  } catch {
    return null;
  }
}
