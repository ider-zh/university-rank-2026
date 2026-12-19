// Pure checks shared by the exporter, credits page and browser.
export function cleanTitle(title) {
  return typeof title === 'string' ? title.replace(/^(?:\s*file\s*:\s*)+/i, '').trim() : title;
}

export function authorized(item) {
  return item.reviewed === true && licensed(item);
}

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

export function validManifest(value, id, release, preview = false) {
  if (value?.schemaVersion !== 1 || value.id !== id || value.release !== release ||
      (!preview && value.preview) || !/^Q[1-9]\d*$/.test(id) || !Array.isArray(value.photos)) return false;
  const hashes = new Set();
  for (const p of value.photos) {
    if (typeof p?.hash !== 'string' || !/^[a-f0-9]{64}$/.test(p.hash) || hashes.has(p.hash) ||
        p.url !== `/media/${release}/campus/${id}/${p.hash}.webp` ||
        ![p.width, p.height].every(n => Number.isInteger(n) && n > 0) ||
        !Array.isArray(p.caption) || p.caption.length !== 3 || !p.caption.some(text) ||
        !p.caption.every(line => line === null || text(line)) ||
        !validScore(p.parts, p.total) || p.low !== (p.total !== null && p.total < 70) ||
        p.small !== (Math.max(p.width, p.height) < 1024 || Math.min(p.width, p.height) < 480) ||
        !Array.isArray(p.credits) || !p.credits.length ||
        !p.credits.every(c => text(cleanTitle(c?.title)) && text(c.author) && licensed(c))) return false;
    hashes.add(p.hash);
  }
  return true;
}
