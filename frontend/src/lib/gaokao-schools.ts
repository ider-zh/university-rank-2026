import { read, type Site } from './site';
import type { Language } from './gaokao-copy';

export type School = { school_id: number; title: string; qid?: string };

export function profilePath(locale: Language, code: string, query = new URLSearchParams(), qid?: string) {
  const path = '/' + locale + '/university/';
  const slug = qid ? qid + '/' : '';
  const params = new URLSearchParams();
  if (!slug) params.set('school', code);
  for (const key of ['year', 'province', 'subject', 'batch', 'q', 'page', 'majorPage', 'selected']) {
    const value = query.get(key);
    if (value) params.set(key, value);
  }
  return path + slug + (params.size ? '?' + params : '') + '#gaokao';
}

export async function admissionSchools(site: Site, signal: AbortSignal) {
  const schools = await read<Record<string,string>>(site, 'admissions/schools', signal);
  if (!Object.entries(schools).every(([id,title]) => /^[1-9]\d*$/.test(id) && typeof title === 'string')) throw Error('Invalid directory');
  return schools;
}
