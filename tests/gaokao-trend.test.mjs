import test from 'node:test';
import assert from 'node:assert/strict';
import {
  buildTrend, classify, index2025, normalize2025, normalize2026, parseName, MANIFEST_SHA256, EXPECTED,
} from '../backend/pipelines/admissions/gaokao/trend-2025.mjs';
import { normalizeCampus } from '../backend/pipelines/admissions/gaokao/trend-labels.mjs';

const r = (over = {}) => normalize2025({
  school_id: 1, admission_province_id: 11, batch_name: '本科批', subject_category: '综合',
  admission_type: '-', major_code: '01', major_name: '计算机科学与技术', score_min: 600, rank_min: 5000,
  ...over,
});

test('charter-style annotations are peeled off and only real campuses count', () => {
  assert.deepEqual(parseName('计算机科学与技术（计算机科学实验班）'), { name: '计算机科学与技术', note: '计算机科学实验班', campus: '' });
  assert.equal(parseName('理科试验班（福建）（生命科学与医药健康类）（办学地点：翔安校区）').campus, '翔安校区');
  assert.equal(parseName('临床医学（北华大学丰满校区）').campus, '北华大学丰满校区');
  assert.equal(parseName('金融学（学校开设雅思教学等相关课程）').campus, '');
  assert.equal(parseName('汉语言文学').name, '汉语言文学');
  assert.equal(normalize2025({ school_id: 2, admission_province_id: 11, major_name: '法学', campus_text: '（都江堰校区）' }).campus, '都江堰校区');
});

test('a single exact match pairs, a changed code stays out of the comparable count', () => {
  const index = index2025([r()]);
  const exact = classify(index, normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '计算机科学与技术', score_min: 610, rank_min: 4800, source_line: 5 }, 11));
  assert.equal(exact.status, 'matched');
  assert.equal(exact.hit.score, 600);
  const recoded = classify(index, normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '07', major_name: '计算机科学与技术', score_min: 610 }, 11));
  assert.equal(recoded.status, 'tier2');
  assert.equal(recoded.reason, 'major-code-changed');
});

test('annotations on either side still pair on the base name', () => {
  const index = index2025([r({ major_name: '金融学（学校开设雅思教学等相关课程）' })]);
  const hit = classify(index, normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '金融学', score_min: 590 }, 11));
  assert.equal(hit.status, 'matched');
});

test('two annotated variants stay ambiguous instead of being collapsed', () => {
  const index = index2025([
    r({ major_name: '口腔医学（八年制）', major_code: '01', score_min: 690, rank_min: 100 }),
    r({ major_name: '口腔医学（五年制）', major_code: '02', score_min: 660, rank_min: 900 }),
  ]);
  const result = classify(index, normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '口腔医学', score_min: 665 }, 11));
  assert.equal(result.status, 'excluded');
  assert.equal(result.reason, 'ambiguous-multiple-scores');
  assert.equal(result.candidates, 2);
});

test('identical duplicate rows are not treated as ambiguity', () => {
  const index = index2025([r(), r()]);
  assert.equal(classify(index, normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '计算机科学与技术', score_min: 610 }, 11)).status, 'matched');
});

test('missing keys and changed dimensions are reported, never matched', () => {
  const index = index2025([r(), r({ school_id: 2, major_name: '法学', major_code: '02' })]);
  const miss = { school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '计算机科学与技术' };
  assert.equal(classify(index, normalize2026({ ...miss, major_code: '' }, 11)).reason, 'missing-major-code');
  assert.equal(classify(index, normalize2026({ ...miss, batch_name: '本科提前批' }, 11)).reason, 'batch-mismatch');
  assert.equal(classify(index, normalize2026({ ...miss, subject_category: '物理类' }, 11)).reason, 'subject-mismatch');
  assert.equal(classify(index, normalize2026({ ...miss, major_name: '软件工程' }, 11)).reason, 'no-2025-record');
  assert.equal(classify(index, normalize2026({ ...miss, school_id: 99 }, 11)).reason, 'no-2025-school');
  assert.equal(classify(index, normalize2026({ school_id: 2, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '02', major_name: '法学' }, 11)).status, 'matched');
});

test('a one-sided admission type is not comparable but is reported separately', () => {
  const index = index2025([r({ admission_type: '中外合作办学' })]);
  const row = normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '计算机科学与技术', score_min: 610 }, 11);
  assert.equal(classify(index, row).status, 'tier2');
  const conflict = normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '护理类', major_code: '01', major_name: '计算机科学与技术', score_min: 610 }, 11);
  assert.equal(classify(index, conflict).reason, 'type-mismatch');
});

test('trend pairs keep only two verified years and never fill a gap', () => {
  const y2025 = [r(), r({ school_id: 3, major_name: '法学', major_code: '05', score_min: 580 })];
  const y2026 = [
    { ...normalize2026({ school_id: 1, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '01', major_name: '计算机科学与技术', score_min: 610, rank_min: 4700, source_line: 9 }, 11), provinceName: '北京' },
    { ...normalize2026({ school_id: 2, batch_name: '本科批', subject_category: '综合', admission_type: '-', major_code: '09', major_name: '数学与应用数学', score_min: 620, source_line: 10 }, 11), provinceName: '北京' },
  ];
  const trend = buildTrend({ y2025, y2026 });
  assert.equal(trend.strict.length, 1);
  assert.equal(trend.strict[0].source_line, 9);
  assert.equal(trend.strict[0].score_2025, 600);
  assert.equal(trend.strict[0].score_2026, 610);
  assert.equal(trend.reasons['no-2025-school'], 1);
  assert.ok(!('score_2027' in trend.strict[0]));
});

test('campus normalisation only removes generic prefixes, spacing and punctuation', () => {
  assert.equal(normalizeCampus('在思明校区'), '思明校区');
  assert.equal(normalizeCampus('办学地点：思明校区'), '思明校区');
  assert.equal(normalizeCampus('第一年在江宁校区'), '江宁校区');
  assert.equal(normalizeCampus('思 明 校 区'), '思明校区');
  assert.equal(normalizeCampus('（翔安校区）'), '翔安校区');
  // Different campuses must never collapse into one another.
  assert.notEqual(normalizeCampus('翔安校区'), normalizeCampus('思明校区'));
  assert.notEqual(normalizeCampus('大庆校区'), normalizeCampus('大庆校区学习'));
  assert.equal(normalizeCampus(''), '');
});

test('the accepted manifest is pinned to the reviewed digest', () => {
  assert.equal(MANIFEST_SHA256, '37c2bc7fc898ee81268ad2ac241c2ac48e5734c506b612ca637222c5b895876e');
  assert.deepEqual(EXPECTED, { files: 3056, rows: 777901, provinces: 31, emptyFiles: 212 });
});
