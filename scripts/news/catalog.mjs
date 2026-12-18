import { readFileSync } from 'node:fs';
const readJSON = url => JSON.parse(readFileSync(url, 'utf8'));
export const { release } = readJSON(new URL('../../src/data/catalog.json', import.meta.url));
const catalog = new URL(`../../public/data/${release}/`, import.meta.url);
export const schools = new Map(readJSON(new URL('ranking.json', catalog)).universities.map(u => [u.id, u]));
const alternateNames = new Map([
  ['Q34433', ['Oxford University']],
  ['Q35794', ['Cambridge University']],
]);

export function clean(value) {
  return typeof value === 'string' ? value.replace(/[\u200B\uFEFF]/g, '').replace(/\s+/g, ' ').trim() : '';
}

export function normalize(value) {
  return clean(value).normalize('NFKC').toLowerCase().replace(/[’‘]/g, "'").replace(/[–—]/g, '-');
}

// The query is never an acronym. Require the exact institution label and an independent
// source credit on the catalogued academic domain. Country checks reject homonyms.
export function identity(qid) {
  const school = schools.get(qid);
  if (!school) return;
  const { profiles } = readJSON(new URL(`universities/${qid}.json`, catalog));
  const { en, zh } = school.names;
  const names = [en, zh, profiles.en?.name, profiles.zh?.name, ...(alternateNames.get(qid) ?? [])];
  const aliases = names.map(clean).filter(name =>
    (/\p{L}{2,}.*\s+.*\p{L}{2,}/u.test(name) && !/^[A-Z\s.]+$/.test(name))
    || /[\p{Script=Han}]{4,}/u.test(name)
    || (name === en && /^\p{Lu}\p{Ll}{5,}$/u.test(name)));
  const query = aliases[0];
  const website = profiles.en?.website || profiles.zh?.website;
  if (!query || !URL.canParse(website)) return;
  const home = new URL(website);
  if (!/^https?:$/.test(home.protocol) || home.username || home.password || home.port) return;
  home.protocol = 'https:';
  home.hash = home.search = '';
  const host = home.hostname.replace(/^www\./, '');
  const suffix = host.split('.').at(-1);
  const region = school.countryCode === 'GB' ? 'uk' : school.countryCode?.toLowerCase();
  if (suffix.length === 2 && suffix !== 'eu' && suffix !== region) return;
  const allowed = new Set(aliases.map(normalize));
  return {
    query, host, website: home.href, country: school.countryCode, aliases: [...new Set(aliases)],
    location: profiles.en?.infobox?.find(field => field.key === 'location')?.value,
    matches: label => allowed.has(normalize(label)),
    owns(link) {
      if (!URL.canParse(link)) return false;
      const url = new URL(link);
      return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password && !url.port
        && (url.hostname === host || url.hostname.endsWith('.' + host));
    },
  };
}

