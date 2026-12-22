import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(path, 'utf8');

test('static school page reads the profile and suppresses the duplicated introduction', () => {
  const page = read('src/pages/[locale]/university/[id].astro');
  assert.match(page, /schoolProfileFor\(catalogRelease, university\.id\)/);
  assert.match(page, /showSummary=\{!schoolProfile\}/);
  assert.match(page, /\{!schoolProfile && <SchoolOverview/);
  assert.match(page, /mode=\{schoolProfile\?'rankings-only':'full'\}/);
  // Japanese route must be generated alongside zh/en.
  assert.match(page, /return \['zh', 'en', 'ja'\]\.flatMap/);
});

test('both routes title a ja page with the profile name', () => {
  const page = read('src/pages/[locale]/university/[id].astro');
  // The helper takes optional catalogue/English fallbacks; assert the ja
  // profile-name wiring rather than an exact argument count.
  assert.match(page, /profileDisplayName\(schoolProfile, locale\b/);
  assert.match(page, /<Layout title=\{heroName\}/);
  const component = read('src/components/UniversityDetail.tsx');
  assert.match(component, /profileDisplayName\(schoolProfile, language\b/);
  assert.match(component, /<SchoolHeader name=\{heroName\}/);
});

test('dynamic school page uses the profile API, then static JSON, with English fallback', () => {
  const component = read('src/components/UniversityDetail.tsx');
  assert.match(component, /profileApiUrl\(apiBase, id, release\)/);
  assert.match(component, /profileUrl\(release, id\)/);
  assert.match(component, /validateSchoolProfile\(/);
  assert.match(component, /fallbackLocale: 'en'/);
  assert.match(component, /allowReleaseFallback: viaApi/);
  assert.match(component, /setProfileState\('invalid'\)/);
  assert.match(component, /showSummary=\{!schoolProfile\}/);
  assert.match(component, /mode=\{schoolProfile\?'rankings-only':'full'\}/);
  assert.match(component, /dataset\.profileLoad/);
});

test('the markdown renderer never injects HTML', () => {
  for (const file of ['src/components/Markdown.tsx', 'src/components/SchoolProfile.tsx']) {
    const source = read(file);
    assert.doesNotMatch(source, /dangerouslySetInnerHTML|innerHTML\s*=|set:html/);
  }
});

test('the old catalogue infobox keeps its rankings when a profile supplies the facts', () => {
  const infobox = read('src/components/Infobox.tsx');
  assert.match(infobox, /mode\?: "full" \| "rankings-only"/);
  assert.match(infobox, /const showFields = mode === "full"/);
});

test('no-school-profile builds leave the old introduction untouched', () => {
  const page = read('src/pages/[locale]/university/[id].astro');
  // Fallback branch still renders SchoolOverview with the verified catalogue text.
  assert.match(page, /\{!schoolProfile && <SchoolOverview value=\{overview\} locale=\{catalogLocale\} \/>\}/);
  // Japanese fallback states the gap instead of pretending the profile exists.
  assert.match(page, /locale === 'ja' && <p lang="ja"/);
});