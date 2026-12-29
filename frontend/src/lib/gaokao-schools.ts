import links from '../data/gaokao-links.json';
import type { Language } from './gaokao-copy';

export type School = { school_id: number; title: string; qid?: string };
export const schoolFor = (qid: string) => links.find((link) => link.qid === qid);
export const schoolByCode = (code: string) => links.find((link) => String(link.school_id) === code);

// These two schools also have featured profiles with alumni. Keep code-based
// entries on the same route as the rankings. Japanese uses the dynamic profile.
const featured = new Set(['Q16952', 'Q16955']);

export function profilePath(locale: Language, code: string, query = new URLSearchParams()) {
  const pair = schoolByCode(code);
  const path = '/' + locale + '/university/';
  const slug = pair && locale !== 'ja' && featured.has(pair.qid) ? pair.qid + '/' : '';
  const params = new URLSearchParams();
  if (!slug) params.set(pair ? 'id' : 'school', pair?.qid ?? code);
  for (const key of ['year', 'province', 'subject', 'batch', 'q', 'page', 'majorPage', 'selected']) {
    const value = query.get(key);
    if (value) params.set(key, value);
  }
  return path + slug + (params.size ? '?' + params : '') + '#gaokao';
}

let pending: Promise<Record<string, string>> | undefined;
export function admissionSchools() {
  return (pending ??= fetch('/data/admissions-schools.json')
    .then((response) => {
      if (!response.ok) throw Error('HTTP ' + response.status);
      return response.json() as Promise<Record<string, string>>;
    })
    .catch((error) => {
      pending = undefined;
      throw error;
    }));
}
