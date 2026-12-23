// Pure checks shared by the exporter, credits page and browser.
//
// Rights/review model (2026-12-19 owner decision): publication no longer
// blocks on a human review signature or a license-validity check. A record
// that carries a readable image and a basic manifest entry is published;
// missing review or rights information is reported as `pending-rights` for
// display/record keeping only. Integrity checks (hash, WebP format, URL
// scheme, dimensions, captions, scores, schema shape) still fail closed.
export function cleanTitle(title) {
  return typeof title === 'string' ? title.replace(/^(?:\s*file\s*:\s*)+/i, '').trim() : title;
}

/**
 * Descriptive classification: does this credit carry a recognized,
 * attribution-ready free license record. This is metadata classification
 * only; it is never used as a publish blocker.
 */
export function licensed(item) {
  const license = /^(CC BY|CC BY-SA) ([1-4]\.0|2\.5)$/.exec(item.license);
  const path = license
    ? 'licenses/' + (license[1] === 'CC BY' ? 'by' : 'by-sa') + '/' + license[2]
    : item.license === 'CC0'
      ? 'publicdomain/zero/1.0'
      : null;
  return (
    typeof item.author === 'string' && Boolean(item.author.trim()) &&
    Boolean(path) &&
    typeof item.source === 'string' && /^https:\/\/commons\.wikimedia\.org\/wiki\/File:[^\s]+$/u.test(item.source) &&
    ['', '/', '/deed.en'].some((end) => item.licenseUrl === 'https://creativecommons.org/' + path + end)
  );
}

/** Rights clearance label shown on the record; never fabricated as cleared. */
export function rightsStatus(item) {
  return licensed(item) ? 'licensed' : 'pending-rights';
}

/**
 * Back-compat eligibility predicate. Historically this required a review
 * signature plus a cleared license; under the 2026-12-19 decision those are
 * no longer publication gates, so a record with a stable hash counts as
 * eligible. Callers still verify bytes, format and schema separately.
 */
export function authorized(item) {
  return Boolean(item) && typeof item.hash === 'string' && /^[a-f0-9]{64}$/.test(item.hash);
}

const limits = [35, 30, 20, 15];
const forbidden = /Q[1-9]\d+|UNITID|AI 辅助|生成|来源|授权|翻译|wikimedia|machine translation|機械翻訳|出典|https?:\/\/|待人工复核/i;
const text = value => typeof value === 'string' && value.trim().length > 0 && !forbidden.test(value);

export function captionFor(photo, index) {
  return photo.caption[index] || photo.caption[1] || photo.caption[0] || photo.caption[2];
}

export function altText(photo, index) {
  const line = captionFor(photo, index);
  return photo.total == null ? line : `${line} · ${photo.total}/100`;
}

export function validScore(parts, total) {
  if (parts === null) return total === null;
  return Array.isArray(parts) && parts.length === limits.length &&
    parts.every((n, i) => Number.isInteger(n) && n >= 0 && n <= limits[i]) &&
    parts.reduce((sum, n) => sum + n, 0) === total;
}

// A credit needs an identifiable author and a safe source URL to be listed;
// license text/URL are preserved as recorded but a non-standard or missing
// license is reported as pending-rights rather than rejected here.
const SAFE_SOURCE = /^https?:\/\/[^\s]+$/u;

function validCredit(credit) {
  if (credit == null || typeof credit !== 'object') return false;
  return (
    typeof credit.title === 'string' && Boolean(cleanTitle(credit.title)) &&
    typeof credit.author === 'string' && Boolean(credit.author.trim()) &&
    typeof credit.source === 'string' && SAFE_SOURCE.test(credit.source)
  );
}

const EMPTY_REASONS = new Set(['no_candidate', 'all_failed', 'rights_blocked_internal']);

// An update can only reference the current school and a content-addressed CDN object.
export function mergeCampusUpdates(base, delta, id, release) {
  if (!delta || delta.id !== id || delta.release !== release || !Array.isArray(delta.photos)) return base;
  const photos = [...(base?.photos ?? [])];
  const known = new Set(photos.map(p => p.hash));
  for (const p of delta.photos) {
    if (!p || known.has(p.hash) || !Array.isArray(p.credits) || !p.credits.length ||
        !p.credits.every(c => typeof c?.source === 'string' && c.source.startsWith('https://commons.wikimedia.org/wiki/File:') &&
          typeof c.licenseUrl === 'string' && /^https?:\/\/creativecommons\.org\//.test(c.licenseUrl) &&
          typeof c.license === 'string' && c.license)) continue;
    const photo = {hash:p.hash, caption:p.caption, width:p.width, height:p.height, credits:p.credits,
      parts:null, total:null, low:false, small:Math.max(p.width,p.height)<1024 || Math.min(p.width,p.height)<480,
      url:'/media/'+release+'/campus/'+id+'/'+p.hash+'.webp', streamed:true, rightsStatus:'licensed'};
    if (validManifest({id,release,schemaVersion:1,photos:[photo]},id,release)) {
      known.add(photo.hash);
      photos.push(photo);
    }
  }
  return photos.length ? {schemaVersion:1,id,release,photos,galleryStatus:'ready'} : base;
}

export function validManifest(value, id, release, preview = false) {
  if (value?.schemaVersion !== 1 || value.id !== id || value.release !== release ||
      (!preview && value.preview) || !/^Q[1-9]\d*$/.test(id) || !Array.isArray(value.photos)) return false;

  // Terminal empty state: an explicit finished-run marker with a known reason.
  // A bare `{photos: []}` without this marker is treated as no gallery.
  if (value.photos.length === 0) {
    return value.galleryStatus === 'empty' &&
      EMPTY_REASONS.has(value.emptyReason) &&
      typeof value.runId === 'string' && Boolean(value.runId) &&
      Number.isFinite(Date.parse(value.generatedAt));
  }

  const hashes = new Set();
  for (const p of value.photos) {
    if (typeof p?.hash !== 'string' || !/^[a-f0-9]{64}$/.test(p.hash) || hashes.has(p.hash) ||
        p.url !== `/media/${release}/campus/${id}/${p.hash}.webp` ||
        ![p.width, p.height].every(n => Number.isInteger(n) && n > 0) ||
        !Array.isArray(p.caption) || p.caption.length !== 3 || !p.caption.some(text) ||
        !p.caption.every(line => line === null || text(line)) ||
        !validScore(p.parts, p.total) || p.low !== (p.total !== null && p.total < 70) ||
        p.small !== (Math.max(p.width, p.height) < 1024 || Math.min(p.width, p.height) < 480) ||
        !Array.isArray(p.credits) || !p.credits.every(validCredit)) return false;
    if (p.rightsStatus !== undefined && p.rightsStatus !== 'licensed' && p.rightsStatus !== 'pending-rights') return false;
    hashes.add(p.hash);
  }
  return true;
}

/**
 * Read a campus manifest response and return the validated manifest, or null
 * when the school has no gallery. A 404, an SPA HTML fallback (200 text/html),
 * or a malformed body all resolve to null: the caller must never render a
 * broken image or surface a parse error in the UI. Diagnostic details may be
 * logged in development, but the page itself stays intact.
 */
export async function readManifest(response, id, release, preview = false) {
  if (response == null || response.ok === false) return null;
  const type = typeof response.headers?.get === 'function'
    ? response.headers.get('content-type') ?? ''
    : '';
  if (!type.includes('application/json')) return null;
  let value = null;
  try {
    value = await response.json();
  } catch {
    return null;
  }
  return validManifest(value, id, release, preview) ? value : null;
}
