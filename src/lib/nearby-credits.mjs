import credits from '../data/nearby-credits.json' with { type: 'json' };

// The extra placement requirement follows a particular work, including on
// cached albums. Never take markup or link targets from a live response.
export function nearbyCredit(id, hash, locale) {
  const entry = credits.find(item => item.id === id && item.hash === hash);
  if (!entry) return null;
  const author = typeof entry.author === 'string' ? entry.author : entry.author[locale];
  return { ...entry, author };
}
