import { pathToFileURL } from 'node:url';
import { readFileSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { dirname, join } from 'node:path';
const readJSON = url => JSON.parse(readFileSync(url, 'utf8'));
const path = process.env.NEWS_ROSTER;
const digest = value => createHash('sha256').update(value).digest('hex');
export let release, schools;
let catalog, signature, checksum;

export function validateRoster({sha256, ...data}) {
  const { universities, topCount, qualityPassedCount } = data;
  if (data.schemaVersion !== 1 || !/^catalog-\d{8}T\d{6}Z$/.test(data.release)
    || !/^\d{8}$/.test(data.sourceSnapshot) || data.ruleVersion !== 'higher-education-v2'
    || !Array.isArray(universities) || qualityPassedCount !== universities.length
    || !Number.isInteger(topCount) || topCount < 1 || topCount > universities.length
    || digest(JSON.stringify(data)) !== sha256) throw Error('Invalid news roster');
  const next = new Map();
  for (const row of universities) {
    const { id, names, countryCode, website } = row;
    const url = new URL(website);
    if (!/^Q[1-9]\d*$/.test(id) || next.has(id) || !/^[A-Z]{2}$/.test(countryCode)
      || !clean(names.en) || !clean(names.zh) || !/^https?:$/.test(url.protocol)
      || url.username || url.password) throw Error('Invalid school identity');
    next.set(id, row);
  }
  const ids = [...next.keys()];
  if (digest(ids.slice(0, topCount).join('\n')) !== data.topDigest
    || digest(ids.sort().join('\n')) !== data.qidDigest) throw Error('Roster mismatch');
  return next;
}

// The publisher replaces a single file on a directory mount. Swap only after
// complete validation, including on cold start after a failed publication.
export function reloadRoster() {
  if (!path) return false;
  try {
    const {ino, mtimeNs, size} = statSync(path, {bigint:true});
    const token = [ino, mtimeNs, size].join('/');
    if (signature === token) return false;
    signature = token;
    const data = readJSON(path);
    const next = validateRoster(data);
    if (release && (data.release < release || (release === data.release && checksum !== data.sha256)))
      throw Error('Stale or conflicting roster');
    schools = next;
    release = data.release;
    checksum = data.sha256;
    return true;
  } catch {
    if (!schools) {
      const previous = readJSON(join(dirname(path), 'roster.previous.json'));
      schools = validateRoster(previous);
      release = previous.release;
      checksum = previous.sha256;
    }
    console.warn('news roster retained', release);
    return false;
  }
}
if (path) {
  reloadRoster();
} else {
  // Offline development and parser fixtures do not need a private export.
  const data = process.env.UNIRANK_DATA_ROOT;
  const root = data ? pathToFileURL(data + '/') : new URL('../../../../', import.meta.url);
  ({ release } = readJSON(new URL('src/data/catalog.json', root)));
  catalog = new URL(`public/data/${release}/`, root);
  schools = new Map(readJSON(new URL('ranking.json', catalog)).universities.map(u => [u.id, u]));
}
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
  const profiles = catalog ? readJSON(new URL(`universities/${qid}.json`, catalog)).profiles : {};
  const { en, zh } = school.names;
  const names = [en, zh, profiles.en?.name, profiles.zh?.name, ...(alternateNames.get(qid) ?? [])];
  const aliases = names.map(clean).filter(name =>
    (/\p{L}{2,}.*\s+.*\p{L}{2,}/u.test(name) && !/^[A-Z\s.]+$/.test(name))
    || /[\p{Script=Han}]{4,}/u.test(name)
    || (name === en && /^\p{Lu}\p{Ll}{5,}$/u.test(name)));
  const query = aliases[0];
  const website = school.website || profiles.en?.website || profiles.zh?.website;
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
    id: qid, query, host, website: home.href, country: school.countryCode, aliases: [...new Set(aliases)],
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
