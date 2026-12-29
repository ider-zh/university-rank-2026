// Browser runtime API resolution. Build-time PUBLIC_* variables win; the
// production hostname gets the dedicated API host; local previews stay
// same-origin so they do not accidentally depend on or mutate production.
export const PRODUCTION_API_BASE = 'https://api.unirank.net';
const PRODUCTION_HOSTS = new Set(['unirank.net', 'www.unirank.net', 'university-rank-2026.pages.dev']);

function normalizeBase(value) {
  return typeof value === 'string' ? value.trim().replace(/\/+$/, '') : '';
}

export function resolveProfileApiBase(env = {}, locationLike) {
  const explicit = env.PUBLIC_PROFILE_API_BASE ?? env.PUBLIC_API_BASE;
  if (explicit !== undefined && explicit !== null) return normalizeBase(explicit);
  const hostname = locationLike?.hostname;
  if (typeof hostname === 'string' && PRODUCTION_HOSTS.has(hostname.toLowerCase())) {
    return PRODUCTION_API_BASE;
  }
  return '';
}

export function browserProfileApiBase(env = (typeof import.meta !== 'undefined' ? import.meta.env : {})) {
  const locationLike = typeof globalThis !== 'undefined' ? globalThis.location : undefined;
  return resolveProfileApiBase(env ?? {}, locationLike);
}
