const qid = value => typeof value === 'string' && /^Q[1-9]\d{0,14}$/.test(value);
const hash = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const fields = (value, keys) => object(value) && Object.keys(value).length === keys.length
  && keys.every(key => Object.hasOwn(value, key));
const text = value => typeof value === 'string' && value.trim().length > 0 && !/[\x00-\x1f\x7f]/.test(value);
const locales = ['zh', 'en', 'ja'];

function localized(value, required) {
  return object(value) && Object.keys(value).length >= required &&
    Object.entries(value).every(([lang, item]) => locales.includes(lang) && text(item));
}

function link(value, pattern) {
  if (!text(value) || !pattern.test(value) || !URL.canParse(value)) return false;
  const url = new URL(value);
  return !url.search && !url.hash && pattern.test(url.href);
}

function validCredit(credit, id) {
  return fields(credit, ['creditId', 'title', 'sourceUrl', 'author', 'license', 'licenseUrl', 'modifications']) &&
    credit.creditId === id && text(credit.title) && text(credit.author) && text(credit.license) &&
    credit.modifications === 'Cropped, resized and combined into a WebP image.' &&
    link(credit.sourceUrl, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:.+/) &&
    (link(credit.licenseUrl, /^https:\/\/creativecommons\.org\/(?:licenses|publicdomain)\/.+/) ||
      (credit.license === 'Public domain' && credit.licenseUrl === credit.sourceUrl + '#Licensing'));
}

export function validAlumniSchool(value, universityId) {
  if (!qid(universityId) || value?.universityId !== universityId) return false;
  const { sprite, people, credits } = value;
  const keys = ['universityId', 'sprite', 'people', 'credits'];
  if (!Array.isArray(people) || !people.length || people.length > 16 || !Array.isArray(credits)) return false;
  if (sprite === null) {
    return fields(value, [...keys, 'reviewedThrough']) && Number.isSafeInteger(value.reviewedThrough) &&
      value.reviewedThrough >= people.length && credits.length === 0 &&
      people.every(p => fields(p, ['id', 'names', 'relationshipVerified']) &&
        qid(p.id) && p.id !== universityId && localized(p.names, 1) && p.relationshipVerified === true) &&
      new Set(people.map(p => p.id)).size === people.length;
  }
  if (!fields(value, keys) || credits.length !== people.length ||
      !fields(sprite, ['key', 'sha256', 'bytes', 'width', 'height']) || !hash(sprite.sha256) ||
      sprite.key !== 'alumni/v1/' + universityId + '/' + sprite.sha256 + '.webp' ||
      !Number.isSafeInteger(sprite.bytes) || sprite.bytes < 1 || sprite.bytes > 2 * 1024 * 1024 ||
      sprite.width !== 480 || sprite.height !== Math.ceil(people.length / 4) * 150) return false;

  const ids = new Set(), attributions = new Set();
  for (const [i, person] of people.entries()) {
    if (!fields(person, ['id', 'names', 'descriptions', 'rect', 'relationshipVerified', 'creditId'])) return false;
    const { id, names, descriptions, rect, relationshipVerified, creditId } = person;
    if (!qid(id) || ids.has(id) || relationshipVerified !== true || !localized(names, 1) ||
        !localized(descriptions, 3) || !hash(creditId) || attributions.has(creditId) ||
        !validCredit(credits[i], creditId) || !fields(rect, ['x', 'y', 'width', 'height']) ||
        rect.x !== i % 4 * 120 || rect.y !== Math.floor(i / 4) * 150 ||
        rect.width !== 120 || rect.height !== 150) return false;
    ids.add(id);
    attributions.add(creditId);
  }
  return true;
}

export function validAlumniIndex(value, release) {
  return fields(value, ['schema', 'release', 'schools']) && value.schema === 1 &&
    value.release === release && object(value.schools);
}
