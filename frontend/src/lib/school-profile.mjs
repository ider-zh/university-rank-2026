export * from '../../contracts/school-profile.mjs';

export const profileCopy = {
  zh: {
    introHeading: '学校简介',
    infoboxHeading: '基本信息',
    more: '展开其余信息',
  },
  en: {
    introHeading: 'About the university',
    infoboxHeading: 'Key facts',
    more: 'Show remaining facts',
  },
  ja: {
    introHeading: '大学紹介',
    infoboxHeading: '基本情報',
    more: '残りの項目を表示',
  },
};

export function copyFor(locale) {
  return profileCopy[locale] || profileCopy.zh;
}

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
