import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { buildSync } from 'esbuild';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const module = { exports: {} };
const bundle = buildSync({
  stdin: {
    contents: `
      export * from './src/lib/ranking-display';
      export * from './src/lib/ranking-links';
      export { default as RankingComparison } from './src/components/RankingComparison';
      export { default as SubjectPicker } from './src/components/SubjectPicker';
      export { default as Rankings } from './src/components/Rankings';
    `,
    resolveDir: process.cwd(),
  },
  bundle: true, platform: 'node', format: 'cjs', packages: 'external', write: false, jsx: 'automatic',
});
new Function('module', 'exports', 'require', bundle.outputFiles[0].text)(
  module, module.exports, createRequire(import.meta.url),
);
const { comparisonScores, RankingComparison, SubjectPicker, Rankings } = module.exports;
const { release } = JSON.parse(readFileSync('src/data/catalog.json'));
const { subjects } = JSON.parse(readFileSync(`public/data/${release}/manifest.json`));
const { universities } = JSON.parse(readFileSync(`public/data/${release}/ranking.json`));
const render = (component, props) => renderToStaticMarkup(createElement(component, props));

test('each metric is independent, exact leaders share a mark and a real zero remains a number', () => {
  const tied = comparisonScores([0.62, 0.91, 0.91, 0]);
  assert.deepEqual(tied.map(x => x.label), ['62.00', '91.00', '91.00', '0.00']);
  assert.deepEqual(tied.map(x => x.highest), [false, true, true, false]);
  assert.deepEqual(comparisonScores([0, 0, null]).map(x => x.highest), [true, true, false]);
  assert.deepEqual(comparisonScores([0.6, 0.600001]).map(x => x.highest), [false, true]);
});

test('missing, nonnumeric and out-of-range values cannot create a comparison or win one', () => {
  const absent = [undefined, null, '', '0', NaN, Infinity, false, -1, 2];
  assert.ok(comparisonScores(absent).every(x => x.label === undefined && !x.highest));
  assert.ok(comparisonScores([0.7, ...absent]).every(x => !x.highest));
  assert.ok(!comparisonScores([1])[0].highest);
  assert.deepEqual(comparisonScores([]), []);
});

test('comparison headings identify schools, ties are announced, empty dimensions are omitted', () => {
  const schools = [{ reputation: 0.5, financial: 0 }, { reputation: 0.5, financial: null },
    { reputation: null, financial: 0.4 }].map((metrics, i) => ({ ...universities[i], metrics }));
  const props = { schools, schoolLink: id => '/zh/university/?id=' + id, logos: { [schools[0].id]: '/h.svg' }, fullNotice: false };
  for (const [locale, best] of [['zh', '本项最高'], ['ja', 'この指標で最高'], ['en', 'Highest in this metric']]) {
    const html = render(RankingComparison, { ...props, locale });
    const body = html.split('<tbody>')[1].split('</tbody>')[0];
    assert.equal(body.split('<tr>').length - 1, 2);
    assert.equal(body.split('metric-best').length - 1, 3);
    assert.equal(body.split(best).length - 1, 3);
    assert.equal(body.split('—').length - 1, 2);
    assert.ok(body.includes('<td>0.00</td>'));
    assert.match(html, /<thead>.*<img src="\/h.svg" alt=""/);
    assert.doesNotMatch(html, /NaN|Infinity|logo unavailable|校徽暂缺/);
    assert.equal(render(RankingComparison, { ...props, locale, schools: [] }), '');
  }
});

test('all twenty subjects and overall ranking stay available with distinct engineering labels', () => {
  assert.equal(subjects.length, 20);
  for (const [locale, label, second] of [
    ['zh', '工程学', '工程学科'], ['en', 'Engineering', 'Engineering disciplines'], ['ja', '工学', '工学系分野'],
  ]) {
    const html = render(SubjectPicker, { locale, subjects, ready: true, selected: 'subject-8' });
    assert.equal(html.match(/aria-pressed=/g).length, 21);
    assert.equal(html.match(/aria-pressed="true"/g).length, 1);
    assert.ok(html.includes('value="subject-8" aria-pressed="true"'));
    assert.ok(html.includes('value="subject-7" aria-pressed="false"'));
    assert.ok(html.includes(`<span>${label}</span>`) && html.includes(`<span>${second}</span>`));
    for (const { id } of subjects) assert.ok(html.includes(`value="${id}"`));
    assert.ok(html.includes('value="" aria-pressed="false"'));
  }
});

test('server-rendered table still delivers one first page with two-decimal totals and working links', () => {
  const initial = universities.slice(0, 20);
  for (const locale of ['zh', 'en', 'ja']) {
    const html = render(Rankings, {
      locale, subjects, initial, release, url: '/ranking.json', count: universities.length,
      logos: {}, featured: [initial[0]],
    });
    assert.equal(html.match(/class="ranking-entry"/g).length, 20);
    assert.equal(html.match(/<td data-col="score">/g).length, 20);
    assert.ok(html.includes(`/${locale}/university/${initial[0].id}/`));
    assert.ok(html.includes(`/${locale}/university/?id=${initial[1].id}`));
    for (const university of initial) assert.ok(html.includes('>' + (university.sourceScore * 100).toFixed(2) + '</span>'));
    assert.doesNotMatch(html, /compare-bar|logo unavailable|校徽暂缺/);
  }
});

test('podium marks follow site ranks, including ties, gaps and a missing site rank', () => {
  const initial = [7, 2, 2, 1, 10, undefined, 3].map((siteRank, i) => ({
    ...universities[i], siteRank, sourceRank: 1,
  }));
  const html = render(Rankings, {
    locale: 'en', subjects, initial, release, url: '/ranking.json', count: universities.length,
    logos: {}, featured: [],
  });
  const cells = [...html.matchAll(/<td data-col="rank">(.*?)<\/td>/g)].map(m => m[1]);
  assert.deepEqual(cells.map(cell => cell.match(/data-podium="(\d)"/)?.[1]),
    [undefined, '2', '2', '1', undefined, undefined, '3']);
  assert.equal(html.match(/weight-icon/g).length, 5);
});

test('comparison links allow only a localized home, valid public IDs in order and the anchor', () => {
  const { comparisonIds, comparisonLink } = module.exports;
  const ids = ['Q7', 'Q8', 'Q9', 'Q10', 'Q11'];
  const mixed = ['Q0', 'id', 'Q8', 'Q99999', ' Q7 ', 'Q8', 'Q9', 'Q11', 'Q10'];
  assert.deepEqual(comparisonIds(mixed, new Set(ids)), ['Q8', 'Q7', 'Q9', 'Q11']);
  assert.deepEqual(comparisonIds(['', 'Q3', 'Q1#q'], new Set(ids)), []);
  for (const lang of ['zh', 'en', 'ja']) {
    const url = comparisonLink(lang, ['Q7', 'Q7', 'Q9&search=private', 'Q8'],
      'https://www.unirank.net/zh/?university=private#rankings');
    assert.equal(url, 'https://www.unirank.net/' + lang + '/?compare=Q7,Q8#school-comparison');
  }
});

test('comparison uses only site rank and source score, preserving real zero and missing cells', () => {
  const schools = [
    { ...universities[0], siteRank: undefined, sourceRank: 1, sourceScore: 0, countryCode: null },
    { ...universities[1], siteRank: 74, sourceScore: undefined, countryCode: 'JP' },
  ];
  const props = { schools, schoolLink: id => '/zh/university/?id=' + id, locale: 'zh', logos: {}, fullNotice: false };
  const html = render(RankingComparison, props);
  const facts = html.split('class="compare-facts">')[1].split('</tbody>')[0];
  assert.match(facts, /国家或地区<\/th><td>—<\/td><td>日本/);
  assert.match(facts, /本站综合名次<\/th><td>—<\/td><td>74/);
  assert.match(facts, /本站综合总分<\/th><td>0.00<\/td><td>—/);
  assert.doesNotMatch(render(RankingComparison, { ...props, schools: [schools[0]] }), /本站综合名次|国家或地区/);
});
