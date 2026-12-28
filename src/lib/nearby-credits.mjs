import credits from '../data/nearby-credits.json' with { type: 'json' };

// The extra placement requirement follows a particular work, including on
// cached albums. Never take markup or link targets from a live response.
export function nearbyCredit(id, hash, locale) {
  const entry = credits.find(item => item.id === id && item.hash === hash);
  if (!entry) return null;
  const author = typeof entry.author === 'string' ? entry.author : entry.author[locale];
  return { ...entry, author };
}

// Only reviewed covers whose media record still points to the same work.
export function coverCredit(id, photo) {
  const entry = credits.find(item => item.cover && item.id === id && item.hash === photo?.sha256);
  if (!entry || typeof entry.author !== 'string' || photo.sourcePage !== entry.source || photo.license !== entry.license ||
      photo.licenseUrl !== entry.licenseUrl ||
      !photo.url?.endsWith('/heros/' + id + '.' + entry.hash.slice(0, 16) + '.webp')) return null;
  return { ...entry, author: entry.author };
}
