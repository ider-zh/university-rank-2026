import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(path, 'utf8');

test('all three old school routes share the query profile and retain all sections', () => {
  const shell = read('src/pages/[locale]/university/index.astro');
  assert.match(shell, /languages.map/);
  assert.match(shell, /<UniversityDetail locale=\{locale\} client:load/);
  const routes = read('public/_redirects');
  for (const locale of ['zh','en','ja'])
    assert.ok(routes.includes('/'+locale+'/university/:id/  /'+locale+'/university/  200'));
  const component = read('src/components/UniversityDetail.tsx');
  for (const section of ['SchoolHeader','SchoolProfileView','SchoolNews','SchoolGallery','Infobox','UsSupplement','Gaokao','Alumni'])
    assert.ok(component.includes('<'+section));
});

test('both routes title a ja page with the profile name', () => {
  const component = read('src/components/UniversityDetail.tsx');
  assert.match(component, /profileDisplayName\(schoolProfile, language\b/);
  assert.match(component, /document.title = heroName/);
  assert.match(component, /<SchoolHeader name=\{heroName\}/);
});

test('school page validates the versioned profile with English fallback', () => {
  const component = read('src/components/UniversityDetail.tsx');
  assert.match(component, /section<SchoolProfile>\('profile'\)/);
  assert.match(component, /validateRuntimeProfile\(raw, \{qid:id, release\}\)/);
  assert.doesNotMatch(read('src/components/SchoolHeader.tsx'), /summary|description/i);
  assert.match(component, /mode="rankings-only"/);
  assert.match(component, /dataset\.profileLoad/);
  assert.doesNotMatch(component, /profileUrl|\.json/);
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

test('both routes send the full fallback to the introduction and avoid duplicate teasers', () => {
  const page = read('src/components/UniversityDetail.tsx');
  assert.match(page, /overview=\{withdrawn \? null : overview\}/);
  assert.doesNotMatch(page, /<SchoolOverview|overviewTeaser/);
  assert.match(read('src/components/SchoolProfile.tsx'), /prose\.map/);
  assert.match(page, /<SchoolProfileView profile=\{schoolProfile\}/);
  assert.match(page, /useSite\(\)/);
  assert.match(page, /<details [^>]*open data-alumni/);
  assert.match(read('src/scripts/alumni.ts'), /if \(details.open\) void load\(\)/);
});

import { validateRuntimeProfile } from '../src/lib/school-profile.mjs';
const legacy = {
  qid:'Q49117', release:'catalog-20260913T072051Z', schemaVersion:'school-profile-api-v1',
  profileVersion:'legacy-introductions-v1', fallback:'legacy-introductions',
  locales:{ en:{ descriptionMd:'University of Pennsylvania', infobox:[] } },
};
test('legacy prose can supply English on Japanese pages without fabricating facts', () => {
  const value = validateRuntimeProfile(legacy, legacy);
  assert.equal(value.ok,true);
  assert.deepEqual(value.profile.locales.ja, legacy.locales.en);
  for(const invalid of [{qid:'Q1'},{release:'other'},{fallback:'unknown'},{schemaVersion:'unknown'}])
    assert.equal(validateRuntimeProfile({...legacy,...invalid},legacy).ok,false);
});
test('stale API results cannot use static files', () => {
  assert.equal(validateRuntimeProfile({...legacy,release:'older'},legacy).ok,false);
  assert.doesNotMatch(read('src/lib/school-profile.mjs'), /staticFallback|profileUrl|fetch\(/);
});
