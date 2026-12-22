import test from 'node:test';
import assert from 'node:assert/strict';
import { localeHref, localePath, copyForLocale } from '../src/lib/locale-routing.mjs';
import { profileApiUrl, validateSchoolProfile } from '../src/lib/school-profile.mjs';

test('locale paths replace only the leading locale segment', () => {
  assert.equal(localePath('/zh/university/Q16952/', 'en'), '/en/university/Q16952/');
  assert.equal(localePath('/en/', 'ja'), '/ja/');
  assert.equal(localePath('/university/Q16952', 'zh'), '/zh/university/Q16952');
  assert.throws(() => localePath('/zh/', 'fr'));
});

test('switch href preserves query and hash context', () => {
  const location = { search: '?school=31&province=11&year=2026', hash: '#gaokao' };
  assert.equal(
    localeHref('/zh/university/', 'en', location),
    '/en/university/?school=31&province=11&year=2026#gaokao',
  );
});

test('chrome copy exists for all three locales', () => {
  for (const locale of ['zh', 'en', 'ja']) {
    assert.ok(copyForLocale(locale).rankings);
    assert.equal(copyForLocale(locale).languageNames.ja, '日本語');
  }
});

test('profile API URL uses qid, optional release and optional same-origin base', () => {
  assert.equal(
    profileApiUrl('https://api.example.com/', 'Q16952', 'r1'),
    'https://api.example.com/api/v1/universities/Q16952/profile?release=r1',
  );
  assert.equal(profileApiUrl('', 'Q16952'), '/api/v1/universities/Q16952/profile');
  assert.throws(() => profileApiUrl('https://api.example.com', '../bad'));
  assert.throws(() => profileApiUrl('not a base', 'Q16952'));
});

function profile(locales) {
  return {
    schemaVersion: 'school-profile-v1',
    release: 'r1',
    qid: 'Q16952',
    locales,
  };
}
const enEntry = () => ({
  descriptionMd: 'English introduction.',
  infobox: [
    { key: 'name', label: 'Name', valueMd: 'Peking University' },
    { key: 'city', label: 'City', valueMd: 'Beijing' },
  ],
});

test('runtime validation fills missing ja fields from English, field by field', () => {
  const raw = profile({
    en: enEntry(),
    zh: {
      descriptionMd: '中文简介。',
      infobox: [
        { key: 'name', label: '名称', valueMd: '北京大学' },
        // city is intentionally missing.
      ],
    },
    ja: {
      descriptionMd: '',
      infobox: [
        { key: 'name', label: '名称', valueMd: '' },
        { key: 'city', label: '都市', valueMd: '北京' },
      ],
    },
  });

  // Build-time strict validation still rejects an incomplete release.
  assert.equal(validateSchoolProfile(raw, { release: 'r1', qid: 'Q16952' }).ok, false);

  const result = validateSchoolProfile(
    raw,
    { qid: 'Q16952', release: 'r1' },
    { fallbackLocale: 'en' },
  );
  assert.equal(result.ok, true, JSON.stringify(result.issues));
  assert.equal(result.profile.locales.zh.descriptionMd, '中文简介。');
  assert.deepEqual(result.profile.locales.zh.infobox, [
    { key: 'name', label: '名称', valueMd: '北京大学' },
    { key: 'city', label: 'City', valueMd: 'Beijing' },
  ]);
  assert.equal(result.profile.locales.ja.descriptionMd, 'English introduction.');
  assert.equal(result.profile.locales.ja.infobox[0].valueMd, 'Peking University');
  assert.equal(result.profile.locales.ja.infobox[1].valueMd, '北京');
  assert.ok(result.warnings.some((w) => w.code === 'english-field-fallback'));
});

test('API fallback may serve an older release but still checks schema and qid', () => {
  const legacy = profile({ en: enEntry() });
  legacy.release = 'older-last-good';
  const rejectedQid = validateSchoolProfile(
    legacy,
    { qid: 'Q1' },
    { fallbackLocale: 'en', allowReleaseFallback: true },
  );
  assert.equal(rejectedQid.ok, false);

  const accepted = validateSchoolProfile(
    legacy,
    { qid: 'Q16952', release: 'requested-r2' },
    { fallbackLocale: 'en', allowReleaseFallback: true },
  );
  assert.equal(accepted.ok, true, JSON.stringify(accepted.issues));
  assert.equal(accepted.profile.release, 'older-last-good');
});
