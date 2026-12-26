import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(path, 'utf8');

test('static school page reads the profile and suppresses the duplicated introduction', () => {
  const page = read('src/pages/[locale]/university/[id].astro');
  assert.match(page, /schoolProfileFor\(catalogRelease, university\.id\)/);
  assert.match(page, /showSummary=\{false\}/);
  assert.doesNotMatch(page, /<SchoolOverview/);
  assert.match(page, /mode="rankings-only"/);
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
  const loader = read('src/lib/school-profile.mjs');
  assert.match(component, /requestSchoolProfile\(apiBase, id, release/);
  assert.match(loader, /profileApiUrl\(apiBase, id, release\)/);
  assert.match(loader, /profileUrl\(release, id\)/);
  assert.match(loader, /validateRuntimeProfile\(value, \{qid:id, release\}\)/);
  assert.match(component, /setProfileState\(status\)/);
  assert.match(component, /showSummary=\{false\}/);
  assert.match(component, /mode="rankings-only"/);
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

test('both routes send the full fallback to the introduction and avoid duplicate teasers', () => {
  const page = read('src/pages/[locale]/university/[id].astro');
  for (const source of [page, read('src/components/UniversityDetail.tsx')]) {
    assert.match(source, /overview=\{overview\}/);
    assert.doesNotMatch(source, /<SchoolOverview|overviewTeaser/);
  }
  assert.match(read('src/components/SchoolProfile.tsx'), /prose\.map/);
  assert.match(page, /<SchoolProfileView profile=\{schoolProfile\}/);
  assert.match(page, /refresh client:load/);
  assert.match(page, /<details open [^>]*data-alumni/);
  assert.match(read('src/scripts/alumni.ts'), /if \(details.open\) void load\(\)/);
});

import { validateRuntimeProfile, requestSchoolProfile } from '../src/lib/school-profile.mjs';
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
test('stale API result falls through to matching static file',async t=>{
  const calls=[];
  t.mock.method(globalThis,'fetch',async url=>{
    calls.push(url);
    return Response.json(calls.length===1 ? {...legacy,release:'older'} :
      { ...legacy, schemaVersion:'school-profile-v1' });
  });
  const result=await requestSchoolProfile('',legacy.qid,legacy.release,new AbortController().signal);
  assert.equal(result.profile.release,legacy.release);
  assert.equal(calls.length,2);
  assert.ok(calls[0].includes('/api/v1/universities/Q49117/profile'));
  assert.ok(calls[1].endsWith('Q49117.json'));
});
