import links from '../data/gaokao-links.json';
import type { Language } from './gaokao-copy';

export type School = { school_id: number; title: string; qid?: string };
export const schoolFor = (qid: string) => links.find((link) => link.qid === qid);
export const schoolByCode = (code: string) => links.find((link) => String(link.school_id) === code);

export function profilePath(locale: Language, code: string, query = new URLSearchParams()) {
  const pair = schoolByCode(code);
  const params = new URLSearchParams(pair ? { id: pair.qid } : { school: code });
  for (const key of ['year', 'province', 'subject', 'batch', 'q', 'page', 'majorPage', 'selected']) {
    const value = query.get(key);
    if (value) params.set(key, value);
  }
  return '/' + locale + '/university/?' + params + '#gaokao';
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
