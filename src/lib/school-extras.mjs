// Shared by the browser and the offline publication check. The index is the
// trust boundary: an attachment outside it can never opt itself into display.
export const base = '/data/school-extras/v1/';
export const limit = 128 * 1024;
const qid = /^Q[1-9][0-9]{0,15}$/;
const digest = /^[0-9a-f]{64}$/;
const slug = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const platforms = {
  icourse163: /^https:\/\/www\.icourse163\.org\/course\/[A-Za-z][A-Za-z0-9]{1,31}-[1-9][0-9]{0,15}$/,
  chinaooc: /^https:\/\/www\.chinaooc\.com\.cn\/course\/[0-9a-f]{24}$/,
  youtube: /^https:\/\/www\.youtube\.com\/playlist\?list=PL[A-Za-z0-9_-]{32}$/,
  coursera: /^https:\/\/www\.coursera\.org\/learn\/[a-z0-9]+(?:-[a-z0-9]+)*$/,
  edx: /^https:\/\/www\.edx\.org\/learn\/[a-z0-9]+(?:-[a-z0-9]+)*\/[a-z0-9]+(?:-[a-z0-9]+)*$/,
  mit_ocw: /^https:\/\/ocw\.mit\.edu\/courses\/[a-z0-9]+(?:-[a-z0-9]+)*\/$/,
};
const object = v => !!v && typeof v === 'object' && !Array.isArray(v);
const exact = (v, keys) => object(v) && Object.keys(v).length === keys.length && keys.every(k => Object.hasOwn(v, k));
const matches = (v, pattern) => typeof v === 'string' && pattern.test(v);

// JSON.parse checks syntax but keeps only the last duplicate property. Scan
// complete string tokens in validated JSON, decoding escapes for key equality.
export function parseProjection(bytes) {
  if (bytes.byteLength > limit) throw new SyntaxError('Oversized projection');
  const source = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  const value = JSON.parse(source);
  const stack = [];
  for (const [token] of source.matchAll(/[{}]|"(?:[^"\\]|\\.)*"\s*:?/g)) {
    if (token === '{') stack.push(new Set());
    else if (token === '}') stack.pop();
    else if (token.endsWith(':')) {
      const key = JSON.parse(token.slice(0, -1));
      const keys = stack[stack.length - 1];
      if (keys.has(key)) throw new SyntaxError('Repeated property');
      keys.add(key);
    }
  }
  return value;
}

export function validIndex(index) {
  return exact(index, ['schema_version','by_qid']) && index.schema_version === 1 && object(index.by_qid)
    && Object.entries(index.by_qid).every(([id, hash]) => qid.test(id) && matches(hash, digest));
}

function plain(value, max) {
  return typeof value === 'string' && value.length > 0 && value.length <= max && value.trim() === value
    && /[\p{L}\p{N}]/u.test(value)
    && !/[\p{Cc}\p{Cf}\p{Cs}\p{Zl}\p{Zp}<>]|(?:https?:|www\.|\[.*\]\(|\*\*|&#?\w+;|`)|(?:\.{3}|…|[,，、:：;；])$/iu.test(value);
}

function localized(fields, key) {
  return object(fields) && Object.keys(fields).length > 0 && Object.entries(fields).every(([lang, entry]) =>
    ['zh','en','ja'].includes(lang) && exact(entry, ['reviewed', key]) && entry.reviewed === true
      && plain(entry[key], key === 'title' ? 180 : 220)
      && (lang === 'en' ? /[a-z]/i : lang === 'zh' ? /\p{Script=Han}/u
        : /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u).test(entry[key]));
}

export function validCover(cover) {
  return exact(cover, ['sha256','license','approved']) && cover.approved === true
    && ['owned','CC0-1.0'].includes(cover.license) && matches(cover.sha256, digest);
}

function school(row, id) {
  return row.school_qid === id && row.school_verified === true;
}

function course(row, id) {
  const keys = ['school_qid','school_verified','id','url','platform','locales'];
  if (object(row) && Object.hasOwn(row, 'cover')) keys.push('cover');
  return exact(row, keys) && school(row, id) && matches(row.id, slug) && row.id.length <= 80
    && typeof row.platform === 'string' && Object.hasOwn(platforms, row.platform)
    && (row.platform !== 'mit_ocw' || id === 'Q49108')
    && matches(row.url, platforms[row.platform]) && row.url.length <= 512
    && (!/^https:\/\/www\.icourse163\.org\/course\/PKU-/i.test(row.url) || id === 'Q16952')
    && localized(row.locales, 'title');
}

function person(row, id) {
  return exact(row, ['school_qid','school_verified','person_qid','identity_verified','name_en','locales'])
    && school(row, id) && row.identity_verified === true && matches(row.person_qid, qid)
    && plain(row.name_en, 200) && localized(row.locales, 'bio');
}

export function validEnvelope(data, id) {
  return exact(data, ['schema_version','qid','publication','courses','people']) && data.schema_version === 1
    && matches(id, qid) && data.qid === id && data.publication === 'approved'
    && Array.isArray(data.courses) && data.courses.length <= 30
    && Array.isArray(data.people) && data.people.length <= 64;
}

// Suppress both sides of a collision, never choose an arbitrary winner.
function unique(rows, keys) {
  return rows.filter((item, i) => keys.every(k => !rows.some((other, j) => j !== i && other?.[k] === item?.[k])));
}

export function approvedRows(data, id) {
  if (!validEnvelope(data, id)) return { courses: [], people: [] };
  return {
    courses: unique(data.courses, ['id','url']).filter(r => course(r, id)),
    people: unique(data.people, ['person_qid']).filter(r => person(r, id)),
  };
}

export function personBio(rows, member, lang) {
  const entry = rows.find(p => p.person_qid === member.id && p.name_en === member.names.en);
  // The old roster establishes identity only. It never supplies a sentence.
  return entry?.locales[lang]?.bio ?? '';
}

export function courseCards(rows, id, lang) {
  return rows.flatMap(row => {
    const title = row.locales[lang]?.title;
    if (!title) return [];
    const image = validCover(row.cover) ? base + 'covers/' + id + '/' + row.cover.sha256 + '.webp' : '';
    return [{ id: row.id, title, platform: row.platform, url: row.url, image }];
  });
}

async function read(name, expectedHash) {
  const response = await fetch(base + name, {
    signal: AbortSignal.timeout(8000), credentials: 'omit', redirect: 'error', cache: 'no-store',
  });
  if (!response.ok || !/^application\/json(?:;|$)/i.test(response.headers.get('content-type') || '')
    || Number(response.headers.get('content-length')) > limit) return null;
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength > limit) return null;
  if (expectedHash) {
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    const hex = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('');
    if (hex !== expectedHash) return null;
  }
  return parseProjection(bytes);
}

// One index per document. Both islands share the same in-flight file, including
// failed requests. A reload reads the current index even after a withdrawal.
let index;
const requests = new Map();
export async function schoolExtras(id) {
  if (!matches(id, qid)) return { courses: [], people: [] };
  index ??= read('index.json', undefined).then(value => validIndex(value) ? value.by_qid : {}).catch(() => ({}));
  const hash = (await index)[id];
  if (!hash) return { courses: [], people: [] };
  if (!requests.has(id)) {
    requests.set(id, read(id + '-' + hash + '.json', hash)
      .then(value => approvedRows(value, id)).catch(() => ({ courses: [], people: [] })));
  }
  return requests.get(id);
}
