// school-profile-v1 contract: validation, allowed Markdown subset and copy.
// Pure module: imported by the Astro build, the browser bundle and node tests.
// Treat every profile file as untrusted data; nothing here executes or injects HTML.

export const PROFILE_SCHEMA = 'school-profile-v1';
export const PROFILE_LOCALES = ['zh', 'en', 'ja'];
export const PROFILE_FIELD_ORDER = 'same-keys-across-locales';

const KEY = /^[a-z][A-Za-z0-9_]{0,39}$/;
const SNAKE_KEY = /^[a-z][a-z0-9_]*$/;
const QID = /^Q[1-9]\d*$/;
const RELEASE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/;
const WEBSITE = /^https?:\/\/[^\s<>"'`\\]+$/;
const MAX_DESCRIPTION = 6000;
const MAX_FIELDS = 48;
const MAX_VALUE = 1200;
const MAX_LABEL = 40;

export const profileCopy = {
  zh: {
    introHeading: '学校简介',
    infoboxHeading: '基本信息',
    sourceNote: '资料整理自该学校的主语言及英文百科条目，并按条目修订号留存证据；文字经编辑整理，事实可回查。',
    more: '展开其余信息',
    emptyInfobox: '该学校的百科信息框暂无可整理字段。',
    pending: '该学校三语简介尚在校对，以下沿用已核实的介绍。',
    sample: '示例数据',
  },
  en: {
    introHeading: 'About the university',
    infoboxHeading: 'Key facts',
    sourceNote: 'Compiled from the university’s main-language and English encyclopedia articles, with revision-level evidence retained. Text is editorially condensed; facts remain traceable to source.',
    more: 'Show remaining facts',
    emptyInfobox: 'No infobox fields are available for this university yet.',
    pending: 'The three-language profile for this university is still being checked; the verified introduction below is shown instead.',
    sample: 'Sample data',
  },
  ja: {
    introHeading: '大学紹介',
    infoboxHeading: '基本情報',
    sourceNote: '本文は当該大学の主要言語版および英語版百科事典の項目を整理したもので、版番号単位の根拠を保存しています。事実は出典まで追跡できます。',
    more: '残りの項目を表示',
    emptyInfobox: 'この大学の情報ボックスに整理できる項目はまだありません。',
    pending: 'この大学の三言語紹介は点検作業中です。検証済みの紹介を表示しています。',
    sample: 'サンプルデータ',
  },
};

export function copyFor(locale) {
  return profileCopy[locale] || profileCopy.zh;
}

export function profileUrl(release, qid) {
  if (typeof release !== 'string' || !RELEASE.test(release)) throw new Error('invalid school-profile release');
  if (typeof qid !== 'string' || !QID.test(qid)) throw new Error('invalid school-profile qid');
  return `/school-profiles/v1/${release}/${qid}.json`;
}

// Tom's read-only profile API. An empty base means the frontend is served by
// the same origin/gateway and uses a relative /api route.
export function profileApiUrl(apiBase, qid, release) {
  if (typeof qid !== 'string' || !QID.test(qid)) throw new Error('invalid school-profile qid');
  const base = typeof apiBase === 'string' ? apiBase.trim().replace(/\/+$/, '') : '';
  if (base && !/^https?:\/\/[^\s/]+(?::\d+)?(?:\/[^\s]*)?$/.test(base)) {
    throw new Error('invalid school-profile API base');
  }
  let query = '';
  if (release !== undefined && release !== null && release !== '') {
    if (typeof release !== 'string' || !RELEASE.test(release)) throw new Error('invalid school-profile release');
    query = `?release=${encodeURIComponent(release)}`;
  }
  return `${base}/api/v1/universities/${qid}/profile${query}`;
}

function cloneField(field) {
  return { key: field.key, label: field.label, valueMd: field.valueMd };
}

// Missing ja/zh copy falls back field-by-field to English without hiding
// invalid Markdown in fields that are present. The strict build-time files
// remain complete; this is used for runtime API/legacy fallback responses.
function withEnglishFieldFallback(input) {
  if (!isPlainObject(input) || !isPlainObject(input.locales) || !isPlainObject(input.locales.en)) {
    return { value: input, fallbackPaths: [] };
  }
  const value = structuredClone(input);
  const en = value.locales.en;
  const fallbackPaths = [];
  for (const locale of ['zh', 'ja']) {
    const path = `locales.${locale}`;
    let entry = value.locales[locale];
    if (!isPlainObject(entry)) {
      value.locales[locale] = structuredClone(en);
      fallbackPaths.push(path);
      continue;
    }
    if (!nonEmptyString(entry.descriptionMd, MAX_DESCRIPTION) && nonEmptyString(en.descriptionMd, MAX_DESCRIPTION)) {
      entry.descriptionMd = en.descriptionMd;
      fallbackPaths.push(`${path}.descriptionMd`);
    }
    if (!Array.isArray(entry.infobox) || !Array.isArray(en.infobox)) {
      if (Array.isArray(en.infobox)) {
        entry.infobox = en.infobox.map(cloneField);
        fallbackPaths.push(`${path}.infobox`);
      }
      continue;
    }
    const localByKey = new Map(
      entry.infobox
        .filter((field) => isPlainObject(field) && typeof field.key === 'string')
        .map((field) => [field.key, field]),
    );
    entry.infobox = en.infobox.map((enField) => {
      const local = localByKey.get(enField.key);
      if (!local) {
        fallbackPaths.push(`${path}.infobox.${enField.key}`);
        return cloneField(enField);
      }
      const label = nonEmptyString(local.label, MAX_LABEL) ? local.label.trim() : enField.label;
      const valueMd = nonEmptyString(local.valueMd, MAX_VALUE) ? local.valueMd.trim() : enField.valueMd;
      if (label !== local.label || valueMd !== local.valueMd) {
        fallbackPaths.push(`${path}.infobox.${enField.key}`);
      }
      return { key: enField.key, label, valueMd };
    });
  }
  return { value, fallbackPaths };
}

export function isProfileLocale(value) {
  return PROFILE_LOCALES.includes(value);
}

/**
 * Heading name for a school page. The catalogue only carries zh/en names, so a
 * Japanese page would otherwise be titled with the English proper noun while
 * its introduction and facts box read 日本語. When the catalogue has no name for
 * the locale, fall back to the profile's own `name` fact with emphasis removed.
 */
export function profileDisplayName(profile, locale, catalogName, englishName) {
  if (typeof catalogName === 'string' && catalogName.trim()) return catalogName.trim();
  const entry = profile?.locales?.[locale];
  const field = Array.isArray(entry?.infobox)
    ? entry.infobox.find((item) => item && item.key === 'name')
    : null;
  if (!field || typeof field.valueMd !== 'string') return '';
  const name = field.valueMd
    .replace(/\*+/g, '')
    .replace(/[ \t\u3000]+/g, ' ')
    .trim();
  // "京都大学（Kyoto University）" would repeat the English name printed right
  // under the heading, so drop a trailing gloss that only restates it.
  const gloss = name.match(/^(.*?)\s*[（(]([^（）()]*)[）)]$/);
  if (gloss && typeof englishName === 'string') {
    const letters = (text) => text.toLowerCase().replace(/[^a-z]+/g, '');
    if (letters(gloss[2]) && letters(gloss[2]) === letters(englishName)) return gloss[1].trim();
  }
  return name;
}

function issue(code, path, detail) {
  return { code, path, detail };
}

function isPlainObject(value) {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function nonEmptyString(value, max) {
  return typeof value === 'string' && value.trim().length > 0 && value.length <= max;
}

// Markdown is limited to paragraphs, line breaks, bold and italic. Anything
// richer (HTML, links, images, code, headings, lists, tables) is a contract
// breach rather than something to sanitise at render time.
export function markdownIssues(text) {
  const issues = [];
  if (/[<>]/.test(text)) issues.push('raw-html');
  if (text.includes('](') || text.includes('![')) issues.push('link-or-image');
  if (/\[[^\]\n]*\]/.test(text)) issues.push('bracketed-citation');
  if (text.includes('`')) issues.push('code-span');
  if (/^\s{0,3}#{1,6}\s/m.test(text)) issues.push('heading');
  if (/^\s{0,3}>\s/m.test(text)) issues.push('blockquote');
  if (/^\s*(?:[-+*]|\d+[.)])\s/m.test(text)) issues.push('list');
  if (/^\s*\|/m.test(text) || /\n\s*\|?[-: ]{3,}\|/m.test(text)) issues.push('table');
  if (text.includes('***')) issues.push('nested-emphasis');
  if (hasUnmatchedEmphasis(text)) issues.push('unmatched-emphasis');
  if (text.trim().length === 0) issues.push('empty-text');
  return issues;
}

// Tokenises the allowed inline subset. Unmatched markers stay literal text so
// the caller can reject the document instead of rendering stray asterisks.
export function inlineTokens(text) {
  const tokens = [];
  let buffer = '';
  const flush = () => {
    if (buffer) {
      tokens.push({ type: 'text', value: buffer });
      buffer = '';
    }
  };
  let index = 0;
  while (index < text.length) {
    if (text.startsWith('**', index)) {
      const end = text.indexOf('**', index + 2);
      if (end > index + 2) {
        flush();
        tokens.push({ type: 'strong', value: text.slice(index + 2, end) });
        index = end + 2;
        continue;
      }
      buffer += '**';
      index += 2;
      continue;
    }
    if (text[index] === '*') {
      const end = text.indexOf('*', index + 1);
      const inner = end > -1 ? text.slice(index + 1, end) : '';
      if (end > index + 1 && !inner.includes('\n')) {
        flush();
        tokens.push({ type: 'em', value: inner });
        index = end + 1;
        continue;
      }
      buffer += '*';
      index += 1;
      continue;
    }
    buffer += text[index];
    index += 1;
  }
  flush();
  return tokens;
}

export function hasUnmatchedEmphasis(text) {
  return inlineTokens(text).some(
    (token) => token.type === 'text' && token.value.includes('*'),
  );
}

// Paragraphs are separated by a blank line; a single newline is a hard break.
export function parseMarkdown(text) {
  const value = typeof text === 'string' ? text.replace(/\r\n?/g, '\n') : '';
  return value
    .split(/\n{2,}/)
    .map((block) => block.trim())
    .filter(Boolean)
    .map((block) => ({
      lines: block.split('\n').map((line) => inlineTokens(line.trim())),
    }));
}

/**
 * @param {unknown} value parsed JSON
 * @param {{release?:string,qid:string}} expected
 * @param {{fallbackLocale?:'en',allowReleaseFallback?:boolean}} [options]
 */
export function validateSchoolProfile(value, expected, options = {}) {
  const issues = [];
  let warnings = [];
  let fallbackPaths = [];
  if (options.fallbackLocale === 'en') {
    const fallback = withEnglishFieldFallback(value);
    value = fallback.value;
    fallbackPaths = fallback.fallbackPaths;
  }
  if (!isPlainObject(value)) {
    return { ok: false, issues: [issue('not-an-object', '', 'profile must be a JSON object')] };
  }
  if (value.schemaVersion !== PROFILE_SCHEMA)
    issues.push(issue('schema-version', 'schemaVersion', `expected ${PROFILE_SCHEMA}`));
  if (
    !options.allowReleaseFallback &&
    expected.release !== undefined &&
    value.release !== expected.release
  )
    issues.push(issue('release-mismatch', 'release', `expected ${expected.release}`));
  if (value.qid !== expected.qid)
    issues.push(issue('qid-mismatch', 'qid', `expected ${expected.qid}`));
  const locales = value.locales;
  if (!isPlainObject(locales)) {
    issues.push(issue('locales-missing', 'locales', 'locales object is required'));
    return { ok: false, issues };
  }
  for (const key of Object.keys(locales)) {
    if (!isProfileLocale(key)) warnings.push(issue('unknown-locale', `locales.${key}`, 'ignored'));
  }
  const keyOrder = {};
  for (const locale of PROFILE_LOCALES) {
    const entry = locales[locale];
    const path = `locales.${locale}`;
    if (!isPlainObject(entry)) {
      issues.push(issue('locale-missing', path, 'zh, en and ja are all required'));
      continue;
    }
    if (!nonEmptyString(entry.descriptionMd, MAX_DESCRIPTION)) {
      issues.push(issue('description', `${path}.descriptionMd`, 'expected non-empty Markdown text'));
    } else {
      for (const code of markdownIssues(entry.descriptionMd))
        issues.push(issue(`markdown-${code}`, `${path}.descriptionMd`, code));
    }
    const infobox = entry.infobox;
    if (!Array.isArray(infobox)) {
      issues.push(issue('infobox', `${path}.infobox`, 'expected an array'));
      continue;
    }
    if (infobox.length > MAX_FIELDS)
      issues.push(issue('infobox-size', `${path}.infobox`, `at most ${MAX_FIELDS} fields`));
    const keys = [];
    infobox.forEach((field, index) => {
      const fieldPath = `${path}.infobox[${index}]`;
      if (!isPlainObject(field)) {
        issues.push(issue('field-shape', fieldPath, 'expected an object'));
        return;
      }
      if (typeof field.key !== 'string' || !KEY.test(field.key))
        issues.push(issue('field-key', `${fieldPath}.key`, 'expected a stable lower-case key'));
      else if (!SNAKE_KEY.test(field.key))
        warnings.push(issue('key-style', `${fieldPath}.key`, 'snake_case is the documented style'));
      if (!nonEmptyString(field.label, MAX_LABEL))
        issues.push(issue('field-label', `${fieldPath}.label`, 'expected non-empty label'));
      if (!nonEmptyString(field.valueMd, MAX_VALUE)) {
        issues.push(issue('field-value', `${fieldPath}.valueMd`, 'expected non-empty value'));
      } else {
        for (const code of markdownIssues(field.valueMd))
          issues.push(issue(`markdown-${code}`, `${fieldPath}.valueMd`, code));
        if (field.key === 'website' && !WEBSITE.test(field.valueMd.trim()))
          issues.push(issue('website-scheme', `${fieldPath}.valueMd`, 'expected http(s) URL'));
      }
      keys.push(field.key);
    });
    if (new Set(keys).size !== keys.length)
      issues.push(issue('duplicate-field', `${path}.infobox`, 'field keys must be unique'));
    keyOrder[locale] = keys.join('\u0000');
  }
  const orders = PROFILE_LOCALES.map((locale) => keyOrder[locale]).filter(
    (order) => order !== undefined,
  );
  if (orders.length === PROFILE_LOCALES.length && new Set(orders).size > 1)
    issues.push(issue('field-order', 'locales', 'infobox keys must use the same order in zh, en and ja'));
  if (issues.length) return { ok: false, issues, warnings };
  warnings = [
    ...fallbackPaths.map((path) => ({
      code: 'english-field-fallback',
      path,
      detail: 'Missing localized field was filled from English.',
    })),
    ...warnings,
  ];
  const profile = {
    schemaVersion: PROFILE_SCHEMA,
    release: options.allowReleaseFallback ? value.release : expected.release,
    qid: expected.qid,
    locales: Object.fromEntries(
      PROFILE_LOCALES.map((locale) => [
        locale,
        {
          descriptionMd: locales[locale].descriptionMd.trim(),
          infobox: locales[locale].infobox.map((field) => ({
            key: field.key,
            label: field.label.trim(),
            valueMd: field.valueMd.trim(),
          })),
        },
      ]),
    ),
  };
  return { ok: true, profile, warnings };
}
// A legacy endpoint can supply prose, but cannot certify generated fields.
export function validateRuntimeProfile(value, expected) {
  if (value?.schemaVersion === 'school-profile-api-v1' &&
      value.profileVersion === 'legacy-introductions-v1' && value.fallback === 'legacy-introductions' &&
      isPlainObject(value.locales) && Object.values(value.locales).every(
        entry => Array.isArray(entry?.infobox) && entry.infobox.length === 0)) {
    value = { ...value, schemaVersion: PROFILE_SCHEMA };
  }
  return validateSchoolProfile(value, expected, { fallbackLocale: 'en' });
}

export async function requestSchoolProfile(apiBase, id, release, signal, staticFallback = true) {
  let status = 'missing';
  for (const viaApi of staticFallback ? [true, false] : [true]) {
    if (signal.aborted) break;
    try {
      const url = viaApi ? profileApiUrl(apiBase, id, release) : profileUrl(release, id);
      const response = await fetch(url, {signal: AbortSignal.any([signal, AbortSignal.timeout(8000)])});
      if (!response.ok) continue;
      const value = await response.json();
      const result = viaApi ? validateRuntimeProfile(value, {qid:id, release})
        : validateSchoolProfile(value, {qid:id, release}, {fallbackLocale:'en'});
      if (result.ok) return {status:'ok', profile:result.profile};
      status = 'invalid';
    } catch {
      if (signal.aborted) break;
    }
  }
  return { status, profile:null };
}
