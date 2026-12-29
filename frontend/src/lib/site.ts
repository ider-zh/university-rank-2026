import { METRICS, type CatalogUniversity, type Subject } from './catalog-types';
import { resolveProfileApiBase } from './runtime-config.mjs';

export type Nearby = {
  id: string; hash: string; author: string | Record<string, string>;
  source: string; license?: string; licenseUrl?: string; cover?: boolean;
};
export interface Site {
  version: string;
  release: string;
  sample: string;
  subjects: Subject[];
  universityCount: number;
  excludedCount: number;
  years: number[];
  coverId: string | null;
  alumniIds: string[];
  nearby: Nearby[];
  display: Record<string, Record<string, 'omit' | 'clockwise'>>;
  streamBase: string;
}

export const qid = /^Q[1-9]\d{0,14}$/;
export const api = resolveProfileApiBase({ PUBLIC_API_BASE: import.meta.env.PUBLIC_API_BASE }, globalThis.location);
export const endpoint = api + '/api/v1/site';
export const prefix = (site: Site) => endpoint + '/' + site.version + '/';
export const campusBase = (import.meta.env.PUBLIC_CAMPUS_API_BASE ?? api).replace(/\/+$/, '');

export function https(url: unknown): boolean {
  if (typeof url !== 'string' || !/^https:\/\/[^/]/.test(url) || /[\\\s]/.test(url)) return false;
  try {
    const parsed = new URL(url);
    return !parsed.username && !parsed.password;
  } catch { return false; }
}

export function asset(site: Site, path: string) {
  if (https(path)) return path;
  if (!path.startsWith('/api/v1/site/' + site.version + '/') || /\.\.|[\\?#%]/.test(path)) throw Error('Invalid asset');
  return api + path;
}

export function validUniversity(u: CatalogUniversity) {
  return qid.test(u?.id) && typeof u.names?.en === 'string' && typeof u.names.zh === 'string'
    && (!u.countryCode || /^[A-Z]{2}$/.test(u.countryCode))
    && Number.isFinite(u.sourceRank) && Number.isFinite(u.sourceScore)
    && METRICS.every(key => Number.isFinite(u.metrics?.[key]));
}

export function validateSite(site: Site) {
  if (!/^[a-f0-9]{64}$/.test(site?.version) || !site.release || !site.sample ||
    !Number.isSafeInteger(site.universityCount) || site.universityCount < 0 ||
    !Array.isArray(site.subjects) || !site.subjects.every(s => /^[\w.-]+$/.test(s.id) &&
      typeof s.name === 'string' && s.url === '/api/v1/site/' + site.version + '/subjects/' + s.id) ||
    !Array.isArray(site.years) || !site.years.every(y => Number.isInteger(y) && y >= 1900 && y <= 9999) ||
    !Array.isArray(site.alumniIds) || !site.alumniIds.every(id => qid.test(id)) ||
    (site.coverId !== null && !qid.test(site.coverId)) || !site.display ||
    !Array.isArray(site.nearby) || !site.nearby.every(c => https(c.source) && (!c.licenseUrl || https(c.licenseUrl))) ||
    !https(site.streamBase)) throw Error('Invalid site');
  return site;
}

export async function getJSON<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]),
    credentials: 'omit', redirect: 'error', cache: 'no-cache',
  });
  signal.throwIfAborted();
  if (!response.ok) {
    if (response.status === 409 || response.status === 410) {
      window.dispatchEvent(new CustomEvent('unirank:expired', { detail: url }));
    }
    throw Error(String(response.status));
  }
  if (!response.headers.get('content-type')?.includes('application/json')) throw Error('Expected JSON');
  const body = await response.json();
  signal.throwIfAborted();
  return body;
}

export async function read<T>(site: Site, path: string, signal: AbortSignal) {
  if (!/^[\w./-]+$/.test(path) || path.includes('..')) throw Error('Invalid path');
  return getJSON<T>(prefix(site) + path, signal);
}

export async function optional<T>(site: Site, path: string, signal: AbortSignal) {
  try {
    return await read<T>(site, path, signal);
  } catch (error) {
    if (error instanceof Error && error.message === '404') return null;
    throw error;
  }
}
