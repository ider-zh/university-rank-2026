export function isStandaloneMotto(title = '') {
  const name = title.replace(/^File:/i, '').replaceAll('_', ' ').trim();
  return /^(?:motto|slogan)\s+(?:of\s+|for\s+)|(?:校训|校訓)(?:\s*\.(?:jpe?g|png|svg|webp)$|图片|圖片)/i.test(name);
}
