import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { decodeRows, findGroupInstitution } from '../contracts/gaokao.mjs';
import { gaokaoAllowed } from '../src/lib/gaokao-gate.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const read = (path) => readFileSync(resolve(root, path), 'utf8');
const json = (path) => JSON.parse(read(path));

const YEAR = '2026';
const PROVINCE_ID = 11;
const SCHOOL_ID = 102; // 厦门大学
const PKU_ID = 31; // 北京大学
const SPECIAL_GROUP = '687266';

const shard = json(`public/data/gaokao-${YEAR}/${PROVINCE_ID}.json`);
const institutions = decodeRows(shard, 'institutions');
const majors = decodeRows(shard, 'majors');
const xmuInstitutions = institutions.filter((r) => Number(r.school_id) === SCHOOL_ID);
const xmuMajors = majors.filter((r) => Number(r.school_id) === SCHOOL_ID);

test('link roster keeps the 27 mapped admissions schools and the XMU/PKU QIDs', () => {
  const links = json('src/data/gaokao-links.json');
  assert.equal(links.length, 27);
  assert.deepEqual(
    links.find((x) => x.qid === 'Q1153539'),
    { qid: 'Q1153539', school_id: 102, title: '厦门大学' }
  );
  assert.equal(links.find((x) => x.qid === 'Q16952')?.school_id, PKU_ID);
});

test('XMU Malaysia campus rows stay in their Beijing 2026 group and admission type', () => {
  const index = json(`public/data/gaokao-${YEAR}/index.json`);
  assert.equal(String(index.year), YEAR);
  const province = index.provinces.find((p) => p.id === PROVINCE_ID);
  assert.equal(province.name, '北京');
  assert.deepEqual(province.files.map((f) => f.file), [`${PROVINCE_ID}.json`]);
  assert.equal(shard.id, PROVINCE_ID);

  const campusLine = xmuInstitutions.find((r) => r.source_line === 133);
  assert.ok(campusLine, 'institution source_line 133 must exist');
  assert.equal(campusLine.school, '厦门大学');
  assert.equal(campusLine.subject_category, '综合');
  assert.equal(campusLine.batch_name, '本科批');
  assert.equal(campusLine.special_group, SPECIAL_GROUP);
  assert.equal(campusLine.admission_type, '马来西亚分校');
  assert.match(campusLine.group_name, /01/);

  const accounting = xmuMajors.find((r) => r.source_line === 610);
  assert.ok(accounting, 'accounting major source_line 610 must exist');
  assert.equal(accounting.group_line, 133);
  assert.equal(accounting.subject_category, '综合');
  assert.equal(accounting.batch_name, '本科批');
  assert.equal(accounting.special_group, SPECIAL_GROUP);
  assert.equal(accounting.admission_type, '马来西亚分校');
  assert.match(accounting.major_name, /会计学/);
  assert.match(accounting.major_name, /马来西亚分校/);

  const linked = findGroupInstitution(accounting, xmuInstitutions);
  assert.equal(linked, campusLine);
});

test('a same-numbered main-campus/group collision is never used as the group line', () => {
  const accounting = xmuMajors.find((r) => r.source_line === 610);
  const real = findGroupInstitution(accounting, xmuInstitutions);
  assert.ok(real);

  // Synthetic collision: same school/source_line number but a different group
  // and ordinary admission type. This is the boundary that must not be linked.
  const mainCampus = {
    ...real,
    special_group: '000000',
    group_name: '（99）',
    admission_type: '普通类',
  };
  assert.equal(findGroupInstitution(accounting, [mainCampus]), null);

  const otherType = { ...real, admission_type: '普通类' };
  assert.equal(findGroupInstitution(accounting, [otherType]), null);

  const otherBatch = { ...real, batch_name: '本科提前批A段' };
  assert.equal(findGroupInstitution(accounting, [otherBatch]), null);
});

test('PKU Beijing shard has five institution rows and zero majors without cross-province fill', () => {
  const pkuInstitutions = institutions.filter((r) => Number(r.school_id) === PKU_ID);
  const pkuMajors = majors.filter((r) => Number(r.school_id) === PKU_ID);
  assert.equal(pkuInstitutions.length, 5);
  assert.equal(pkuMajors.length, 0);
  for (const row of pkuInstitutions) {
    assert.equal(row.subject_category, '综合');
    assert.match(row.batch_name, /^本科/);
    assert.equal(row.admission_type, '普通类');
    assert.ok(row.special_group);
  }

  // The province availability index intentionally lists other provinces; the
  // score loader must still fetch only the selected province's own files and
  // reject a shard whose id does not match. No fallback merges other shards.
  const provinces = json(`public/data/gaokao-${YEAR}/school-provinces.json`).schools;
  assert.ok(provinces[String(PKU_ID)].includes(PROVINCE_ID));
  assert.ok(provinces[String(PKU_ID)].length > 1);
  const loader = read('src/lib/gaokao-data.ts');
  assert.match(loader, /shard\.id !== p\.id/);
  assert.match(loader, /p\.files/);
});

test('English and Japanese routes do not mount or load the gaokao module', () => {
  for (const locale of ['en', 'ja']) {
    assert.equal(gaokaoAllowed({ locale, countryCode: 'CN', mapped: true }), false);
  }
  const component = read('src/components/Gaokao.tsx');
  // The gate is in the default export before SchoolLines (and its fetch
  // effects), so blocked locales return null instead of issuing requests.
  const gatePosition = component.indexOf('gaokaoAllowed(');
  const catalogFetchPosition = component.indexOf('schoolCatalog(code)');
  assert.ok(gatePosition >= 0 && catalogFetchPosition >= 0);
  assert.ok(gatePosition < catalogFetchPosition);
});
