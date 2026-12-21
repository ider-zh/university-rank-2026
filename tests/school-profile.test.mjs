import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { join, resolve } from 'node:path';
import {
  PROFILE_LOCALES,
  inlineTokens,
  markdownIssues,
  parseMarkdown,
  profileDisplayName,
  profileUrl,
  validateSchoolProfile,
} from '../src/lib/school-profile.mjs';

const RELEASE = 'catalog-20260913T072051Z';
const fixtureRoot = resolve('tests/fixtures/school-profile-root');
const fixtureDir = join(fixtureRoot, 'school-profiles/v1', RELEASE);

const base = () => ({
  schemaVersion: 'school-profile-v1',
  release: RELEASE,
  qid: 'Q49088',
  locales: {
    zh: {
      descriptionMd: '**哥伦比亚大学**（Columbia University）位于纽约市。',
      infobox: [
        { key: 'established', label: '建校时间', valueMd: '1754' },
        { key: 'website', label: '学校官网', valueMd: 'https://columbia.edu' },
      ],
    },
    en: {
      descriptionMd: '**Columbia University** is in New York City.',
      infobox: [
        { key: 'established', label: 'Established', valueMd: '1754' },
        { key: 'website', label: 'Website', valueMd: 'https://columbia.edu' },
      ],
    },
    ja: {
      descriptionMd: '**コロンビア大学**（Columbia University）はニューヨーク市にあります。',
      infobox: [
        { key: 'established', label: '創立', valueMd: '1754' },
        { key: 'website', label: '公式サイト', valueMd: 'https://columbia.edu' },
      ],
    },
  },
});

const expect = (value, code) => {
  const result = validateSchoolProfile(value, { release: RELEASE, qid: 'Q49088' });
  assert.equal(result.ok, false, `expected rejection for ${code}`);
  assert.ok(
    result.issues.some((issue) => issue.code === code),
    `expected ${code}, got ${result.issues.map((i) => i.code).join(',')}`,
  );
};

test('accepts a complete three-language profile', () => {
  const result = validateSchoolProfile(base(), { release: RELEASE, qid: 'Q49088' });
  assert.equal(result.ok, true);
  assert.deepEqual(Object.keys(result.profile.locales), PROFILE_LOCALES);
  assert.equal(result.profile.locales.ja.infobox[0].key, 'established');
});

test('rejects schema, release and qid mismatches', () => {
  const wrongSchema = base();
  wrongSchema.schemaVersion = 'school-profile-v0';
  expect(wrongSchema, 'schema-version');

  const wrongRelease = base();
  wrongRelease.release = 'catalog-20990101T000000Z';
  expect(wrongRelease, 'release-mismatch');

  const wrongQid = base();
  wrongQid.qid = 'Q13371';
  expect(wrongQid, 'qid-mismatch');
});

test('requires zh, en and ja', () => {
  for (const locale of PROFILE_LOCALES) {
    const value = base();
    delete value.locales[locale];
    expect(value, 'locale-missing');
  }
});

test('rejects empty text and field values', () => {
  const value = base();
  value.locales.en.descriptionMd = '   ';
  expect(value, 'description');

  const field = base();
  field.locales.zh.infobox[0].valueMd = '';
  expect(field, 'field-value');
});

test('rejects unstable keys and duplicate fields', () => {
  const value = base();
  value.locales.zh.infobox[0].key = 'Established Time';
  expect(value, 'field-key');

  const duplicate = base();
  duplicate.locales.en.infobox.push({ key: 'established', label: 'Again', valueMd: '1754' });
  expect(duplicate, 'duplicate-field');
});

test('accepts camelCase keys the backend may emit, with a style warning', () => {
  const value = base();
  for (const locale of PROFILE_LOCALES) value.locales[locale].infobox[0].key = 'formerNames';
  const result = validateSchoolProfile(value, { release: RELEASE, qid: 'Q49088' });
  assert.equal(result.ok, true);
  assert.ok(result.warnings.some((warning) => warning.code === 'key-style'));
});

test('requires the same field order in every language', () => {
  const value = base();
  value.locales.ja.infobox.reverse();
  expect(value, 'field-order');
});

test('keeps markdown to paragraphs, breaks, bold and italic', () => {
  assert.deepEqual(markdownIssues('**粗体**与*斜体*\n\n第二段'), []);
  assert.ok(markdownIssues('<b>孟买</b>').includes('raw-html'));
  assert.ok(markdownIssues('见 [官网](https://example.com)').includes('link-or-image'));
  assert.ok(markdownIssues('脚注[1]').includes('bracketed-citation'));
  assert.ok(markdownIssues('```js\nx\n```').includes('code-span'));
  assert.ok(markdownIssues('# 标题').includes('heading'));
  assert.ok(markdownIssues('- 列表').includes('list'));
  assert.ok(markdownIssues('**未闭合').includes('unmatched-emphasis'));
  assert.ok(markdownIssues('***both***').includes('nested-emphasis'));
});

test('rejects markup smuggled through a profile field', () => {
  const html = base();
  html.locales.en.descriptionMd = '<script>alert(1)</script>';
  expect(html, 'markdown-raw-html');

  const link = base();
  link.locales.ja.descriptionMd = '詳細は[こちら](https://example.com)をご覧ください。';
  expect(link, 'markdown-link-or-image');
});

test('website fields must be plain http(s) URLs', () => {
  const value = base();
  value.locales.en.infobox[1].valueMd = 'javascript:alert(1)';
  expect(value, 'website-scheme');
});

test('parseMarkdown splits paragraphs and hard line breaks', () => {
  const blocks = parseMarkdown('第一行\n第二行\n\n第二段');
  assert.equal(blocks.length, 2);
  assert.equal(blocks[0].lines.length, 2);
  assert.deepEqual(blocks[0].lines[0], [{ type: 'text', value: '第一行' }]);
});

test('inlineTokens keeps bold and italic and leaves plain text intact', () => {
  assert.deepEqual(inlineTokens('**哈佛**与*Veritas*'), [
    { type: 'strong', value: '哈佛' },
    { type: 'text', value: '与' },
    { type: 'em', value: 'Veritas' },
  ]);
});

test('profileUrl is release/qid scoped and rejects unsafe input', () => {
  assert.equal(profileUrl(RELEASE, 'Q49088'), `/school-profiles/v1/${RELEASE}/Q49088.json`);
  assert.throws(() => profileUrl(RELEASE, '../../etc/passwd'));
  assert.throws(() => profileUrl('../public', 'Q49088'));
});

test('isolated three-language fixtures satisfy the contract', () => {
  const files = readdirSync(fixtureDir).filter((name) => name.endsWith('.json'));
  assert.deepEqual(files.sort(), ['Q13371.json', 'Q34433.json', 'Q49088.json']);
  for (const name of files) {
    const value = JSON.parse(readFileSync(join(fixtureDir, name), 'utf8'));
    const result = validateSchoolProfile(value, { release: RELEASE, qid: value.qid });
    assert.equal(result.ok, true, `${name}: ${JSON.stringify(result.issues)}`);
    // The parenthesis defect of the old pipeline must not reappear.
    for (const locale of PROFILE_LOCALES)
      assert.match(result.profile.locales[locale].descriptionMd, /[（(][^）)]+[）)]/);
  }
});

test('page heading falls back to the profile name when the catalogue has no ja name', () => {
  const profile = {
    locales: {
      zh: { infobox: [{ key: 'type', valueMd: '公立' }, { key: 'name', valueMd: '**清华大学**' }] },
      en: { infobox: [{ key: 'type', valueMd: 'Public' }, { key: 'name', valueMd: '**Tsinghua University**' }] },
      ja: { infobox: [{ key: 'type', valueMd: '公立' }, { key: 'name', valueMd: '**清華大学**' }] },
    },
  };
  // A catalogue name always wins.
  assert.equal(profileDisplayName(profile, 'ja', 'Tsinghua University'), 'Tsinghua University');
  assert.equal(profileDisplayName(profile, 'zh', '清华大学'), '清华大学');
  // Without one, the profile supplies the local name with emphasis removed.
  assert.equal(profileDisplayName(profile, 'ja'), '清華大学');
  assert.equal(profileDisplayName(undefined, 'ja'), '');
  assert.equal(profileDisplayName({ locales: {} }, 'ja'), '');
  // A trailing gloss that only repeats the English name is dropped.
  const kyoto = {
    locales: { ja: { infobox: [{ key: 'name', valueMd: '**京都大学**（Kyoto University）' }] } },
  };
  assert.equal(profileDisplayName(kyoto, 'ja', '', 'Kyoto University'), '京都大学');
  assert.equal(profileDisplayName(kyoto, 'ja', ''), '京都大学（Kyoto University）');
});