function safeLink(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password;
  } catch { return false; }
}

export function hasPlacement(credits, id, hash) {
  return credits.some(item => item.id === id && item.hash === hash);
}

export function nearbyCredit(credits, id, hash, locale) {
  const entry = credits.find(item => item.id === id && item.hash === hash);
  if (!entry) return null;
  const author = typeof entry.author === 'string' ? entry.author : entry.author?.[locale];
  if (typeof author !== 'string' || !author.trim() || !safeLink(entry.source) ||
      ((entry.license || entry.licenseUrl) && (typeof entry.license !== 'string' ||
        !entry.license.trim() || !safeLink(entry.licenseUrl)))) return null;
  return { ...entry, author };
}

// Only reviewed covers whose media record still points to the same work.
export function coverCredit(credits, id, photo) {
  const entry = credits.find(item => item.cover && item.id === id && item.hash === photo?.sha256);
  if (!entry || !nearbyCredit(credits,id,entry.hash,'en') || !entry.license || typeof entry.author !== 'string' || photo.sourcePage !== entry.source || photo.license !== entry.license ||
      photo.licenseUrl !== entry.licenseUrl ||
      !photo.url?.endsWith('/heros/' + id + '.' + entry.hash.slice(0, 16) + '.webp')) return null;
  return { ...entry, author: entry.author };
}
