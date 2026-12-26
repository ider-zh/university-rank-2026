// Projection rows have already passed the school-level approval gate upstream.
// A valid URL alone is never sufficient evidence of account ownership.
const profiles = {
  youtube: /^https:\/\/www\.youtube\.com\/(?:channel\/UC[\w-]{22}|@[\w][\w.-]{1,28}[\w])$/,
  x: /^https:\/\/x\.com\/\w{1,15}$/,
  instagram: /^https:\/\/www\.instagram\.com\/(?!.*\.\.)\w(?:[\w.]{0,28}\w)?$/,
  facebook: /^https:\/\/www\.facebook\.com\/(?!.*\.\.)[A-Za-z0-9][A-Za-z0-9.]{0,48}[A-Za-z0-9]$/,
  bilibili: /^https:\/\/space\.bilibili\.com\/[1-9]\d{0,19}$/,
  weibo: /^https:\/\/weibo\.com\/u\/[1-9]\d{0,19}$/,
};
const reserved = new Set([
  'me', 'id', 'fb', 'app', 'apps', 'ad', 'go', 'pg', 'live', 'link', 'links', 'more', 'bookmarks',
  'about', 'accounts', 'api', 'business', 'create', 'developers', 'direct', 'events', 'explore',
  'feed', 'groups', 'hashtag', 'help', 'home', 'i', 'intent', 'legal', 'login', 'logout',
  'marketplace', 'messages', 'notifications', 'oauth', 'p', 'pages', 'people', 'photo', 'photos',
  'plugins', 'policies', 'posts', 'privacy', 'profile.php', 'reel', 'reels', 'search', 'settings',
  'share', 'sharer', 'sharer.php', 'signup', 'status', 'stories', 'tags', 'terms', 'tv',
  'video', 'videos', 'watch', 'web', 'dialog', 'l.php', 'tr', 'ads', 'friends', 'safety',
]);

/** @typedef {{platform:keyof typeof profiles, canonical_url:string}} SocialLink */

/** @param {unknown} value @returns {value is SocialLink} */
export function isSocialLink(value) {
  if (!value || typeof value !== 'object' || Object.keys(value).length !== 2) return false;
  const { platform, canonical_url: url } = /** @type {SocialLink} */ (value);
  if (typeof platform !== 'string' || !Object.hasOwn(profiles, platform) || typeof url !== 'string') return false;
  // Match the entire canonical string before URL normalization. No redirects,
  // credentials, encoded separators, query, fragment or nested content paths.
  if (!profiles[platform].test(url) || /\.php$/i.test(url)) return false;
  return !reserved.has(url.slice(url.lastIndexOf('/') + 1).toLowerCase());
}

/** @param {unknown} rows @returns {rows is SocialLink[]} */
export function validSocialLinks(rows) {
  return Array.isArray(rows) && rows.length > 0 && rows.length <= Object.keys(profiles).length
    && rows.every(isSocialLink) && new Set(rows.map(row => row.platform)).size === rows.length;
}

/** @param {string} qid @param {string} version @param {AbortSignal} signal */
export async function requestSocialLinks(qid, version, signal) {
  if (!/^Q[1-9]\d*$/.test(qid) || !/^[a-f0-9]{16}$/.test(version)) return [];
  try {
    const response = await fetch(`/data/social/${qid}-${version}.json`, { signal, redirect: 'error' });
    if (!response.ok) return [];
    const data = await response.json();
    if (data?.qid !== qid || data.version !== version || !validSocialLinks(data.links)) return [];
    // Bind the response to the exact list approved when this page was built.
    const bytes = new TextEncoder().encode(JSON.stringify(data.links));
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const actual = Array.from(new Uint8Array(digest, 0, 8), byte => byte.toString(16).padStart(2, '0')).join('');
    if (actual === version) return data.links;
  } catch { /* An unavailable projection must not interrupt the school page. */ }
  return [];
}
