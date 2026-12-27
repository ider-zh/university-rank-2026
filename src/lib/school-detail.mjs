/** First readable grapheme of the displayed name, without a leading quote or dash.
 * @param {string} name
 */
export function schoolInitial(name) {
  const text = name.replace(/^[\p{P}\p{Z}\p{C}\s]+/u, '');
  if (!text) return '';
  if (typeof Intl.Segmenter === 'function') {
    return new Intl.Segmenter(undefined, { granularity: 'grapheme' }).segment(text).containing(0)?.segment ?? '';
  }
  return text.match(/^.\p{M}*(?:\u200D.\p{M}*)*/u)?.[0] ?? '';
}

/** Only the rank assigned after admission belongs under the UniRank label.
 * @param {{siteRank?:number}} university
 */
export function displayRank({siteRank}) {
  return typeof siteRank === 'number' && Number.isSafeInteger(siteRank) && siteRank > 0 ? siteRank : undefined;
}

/** Prefer a paragraph, then a sentence. Never slice through a word, URL or emphasis.
 * @param {string} text
 */
export function introductionLead(text) {
  const first = text.trim().split(/\r?\n/)[0].trim();
  const cjk = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(first);
  const limit = cjk ? 180 : 380;
  if (text.trim().length <= limit) return '';
  const sentence = /[。！？][」』”）]?|[.!?]["’”)]?(?=\s)|[；;](?=\s)/gu;
  if (first.length <= limit) return text.trim().length - first.length >= limit / 5 ? first : '';
  const safe = (/** @type {number} */ index) => {
    const prefix = first.slice(0, index);
    return !prefix.replace(/\*\*[^*]+\*\*|\*[^*]+\*/g, '').includes('*')
      && !/\[[^\]]*$|\]\([^)]*$|https?:\/\/\S+$/i.test(prefix);
  };
  for (const match of first.matchAll(sentence)) {
    const end = match.index + match[0].length;
    if (end > limit * 1.2) break;
    if (end >= limit / 3 && safe(end)) return text.trim().length - end >= limit / 5 ? first.slice(0, end) : '';
  }
  // A single very long sentence can still break at a clause or word boundary.
  if (text.trim().length < limit * 1.2) return '';
  const boundary = /[，、,]|\s+|[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}](?=[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}])/gu;
  for (const match of [...first.slice(0, limit).matchAll(boundary)].reverse()) {
    const end = match.index + match[0].length;
    if (end >= limit / 3 && safe(end)) return first.slice(0, end).trimEnd() + '…';
  }
  return '';
}
