import assert from 'node:assert/strict';
import { columns } from '../../contracts/gaokao.mjs';

export const qid = /^Q[1-9]\d{0,14}$/;
export const hash = /^[a-f0-9]{64}$/;
const locales = ['en', 'zh', 'ja'];
const metrics = ['academic', 'reputation', 'financial', 'faculty', 'alumnus'];
const isNumber = n => Number.isSafeInteger(n) && n > 0;

export function pick(value, fields) {
  const out = {};
  for (const key of fields) {
    if (!Object.hasOwn(value, key)) continue;
    const item = value[key];
    assert(item === null || typeof item === 'string' || typeof item === 'boolean' || Number.isFinite(item));
    if (item && /^(website|wikiUrl|sourceUrl|sourcePage|licenseUrl|source|imageSourceUrl)$/.test(key)) {
      const url = new URL(item);
      assert(['https:', 'http:'].includes(url.protocol) && !url.username && !url.password);
    }
    out[key] = item;
  }
  return out;
}

function languages(value, project) {
  return Object.fromEntries(locales.filter(lang => Object.hasOwn(value, lang)).map(lang => [lang, project(value[lang])]));
}

export function university(row) {
  assert(typeof row.id === 'string' && qid.test(row.id));
  assert(isNumber(row.sourceRank) && (row.siteRank === undefined || isNumber(row.siteRank)));
  assert([row.sourceScore, ...metrics.map(key => row.metrics[key])].every(n => Number.isFinite(n) && n >= 0 && n <= 1));
  const names = pick(row.names, locales);
  assert(['zh', 'en'].every(lang => typeof names[lang] === 'string' && names[lang].trim()));
  return { ...pick(row, ['id', 'countryCode', 'continent', 'sourceRank', 'siteRank', 'sourceScore']),
    names, metrics: pick(row.metrics, metrics) };
}

export function profiles(value) {
  assert(value.zh && value.en);
  return languages(value, item => ({
    ...pick(item, ['name', 'description', 'descriptionLanguage', 'website', 'wikiUrl']),
    infobox: item.infobox.map(field => pick(field, ['key', 'label', 'value', 'language'])),
    externalRankings: item.externalRankings.map(rank => pick(rank, ['publisher', 'rank', 'year'])),
  }));
}

export function nearby(item) {
  assert(qid.test(item.id) && hash.test(item.hash));
  return { ...pick(item, ['id', 'hash', 'source', 'license', 'licenseUrl', 'cover']),
    author: typeof item.author === 'string' ? item.author : pick(item.author, locales) };
}

export function alumni(value, id, sample, image) {
  assert(value.universityId === id && value.release === sample);
  const sprite = value.sprite;
  return {
    release: sample, universityId: id,
    sprite: sprite ? { ...pick(sprite, ['width', 'height']), url: image(sprite, sample, 'alumni', id) } : null,
    people: value.people.map(person => ({
      ...pick(person, ['id', 'description', 'descriptionLanguage', 'imageSourceUrl', 'relationshipVerified']),
      names: pick(person.names, locales), rect: pick(person.rect, ['x', 'y', 'width', 'height']),
    })),
  };
}

export function supplement(kind, value, id, release) {
  assert(value.id === id && value.release === release);
  if (kind === 'content') {
    return { id, release, introductions: languages(value.introductions, entry => pick(entry, ['text'])) };
  }
  if (kind === 'overview') {
    return { id, release, paragraphs: languages(value.paragraphs, rows => {
      assert(Array.isArray(rows) && rows.every(text => typeof text === 'string'));
      return rows;
    }) };
  }
  return { id, release, institutions: value.institutions.map(item => ({
    ...pick(item, ['name']),
    outcomes: Object.fromEntries(['median6', 'median10', 'debt', 'repayment3'].filter(key => item.outcomes[key])
      .map(key => [key, pick(item.outcomes[key], ['value', 'unit', 'reportingYear'])])),
    safety: item.safety.map(row => ({
      ...pick(row, ['year', 'campusId', 'campusName', 'category', 'geography', 'facility', 'conflict']),
      metrics: row.metrics.map(metric => pick(metric, ['key', 'value'])),
    })),
  })) };
}

function schools(value, provinces = false) {
  for (const [code, entry] of Object.entries(value)) {
    assert(/^[1-9]\d*$/.test(code));
    assert(provinces ? Array.isArray(entry) && entry.every(isNumber) : typeof entry === 'string');
  }
  return value;
}

export async function admissions(route, json) {
  if (route === 'schools') return schools(await json('public/data/admissions-schools.json'));
  const rows = await json('src/data/gaokao-' + route + '.json');
  return rows.map(row => route === 'links' ? pick(row, ['school_id', 'title', 'qid'])
    : { ...pick(row, ['school_id', 'campus_id']), note: pick(row.note, locales) });
}

export async function gaokao(year, file, json) {
  const dir = 'public/data/gaokao-' + year + '/';
  if (file === 'school-provinces.json') {
    const value = await json(dir + file);
    assert.equal(value.year, year);
    return { year, schools: schools(value.schools, true) };
  }
  const index = await json(dir + 'index.json');
  assert.equal(index.year, year);
  const provinces = index.provinces.map(p => ({
    ...pick(p, ['id', 'name', 'schools', 'institutions', 'majors']),
    files: p.files.map(entry => {
      assert(/^\d+(?:-[a-f0-9]+)?\.json$/.test(entry.file));
      const { schoolIds } = entry;
      if (schoolIds !== undefined) assert(Array.isArray(schoolIds) && schoolIds.every(code => typeof code === 'string' && /^\d+$/.test(code)));
      return { file: entry.file, schoolIds };
    }),
  }));
  if (file === 'index.json') return { year, provinces };
  const province = provinces.find(p => p.files.some(entry => entry.file === file));
  if (!province) return;
  const shard = await json(dir + file);
  const { id, strings, institutions, majors } = shard;
  assert.equal(id, province.id);
  assert(Array.isArray(strings) && strings.every(text => typeof text === 'string'));
  for (const kind of ['institutions', 'majors']) {
    assert(shard[kind].every(row => Array.isArray(row) && row.length === columns[kind].length &&
      row.every(n => n === null || Number.isFinite(n)) && Object.hasOwn(shard.schools, row[0])));
  }
  return { id, strings, schools: schools(shard.schools), institutions, majors };
}
