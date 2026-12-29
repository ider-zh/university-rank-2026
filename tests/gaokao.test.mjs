import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { appendRow, splitProvince, validatePartition } from '../backend/pipelines/admissions/gaokao/build-lines.mjs';
import { assertSameRows, increment, linkGroups, majorKey } from '../backend/pipelines/admissions/gaokao/groups.mjs';
import { decodeRows, displayedNumber, displayText, groupName } from '../contracts/gaokao.mjs';
import { verify } from '../backend/pipelines/admissions/gaokao/verify-lines.mjs';

const fixture = JSON.parse(readFileSync(new URL('fixtures/gaokao/lines.json', import.meta.url)));

test('published 2026 shards preserve field gaps, group links and unique major source rows', async () => {
  const index = JSON.parse(readFileSync(new URL('../public/data/gaokao-2026/index.json', import.meta.url)));
  await verify(index);
});

function build(input = fixture) {
  const provinces = new Map();
  for (const { row, line } of input) {
    appendRow(provinces, { ...row, source_line:line }, row.dataset, row.school_id, row.school_title);
  }
  const result = [];
  for (const p of provinces.values()) {
    const audit = linkGroups(p, 2026);
    const shard = JSON.parse(splitProvince(p)[0].body);
    result.push({ id:p.id, audit, institutions:decodeRows(shard,'institutions'), majors:decodeRows(shard,'majors') });
  }
  return result;
}

test('140 Jilin group 008 uniquely matches 026 without inferring its type', () => {
  const { id, audit, institutions:[i], majors:[m] } = build()[0];
  assert.equal(id,22); // campus province is Beijing (11)
  assert.deepEqual([i.special_group,groupName(i),i.score_min,i.rank_min],['624274','（008）',696,53]);
  assert.deepEqual([m.major_code,m.score_min,m.rank_min],['026',707,12]);
  assert.match(m.major_name,/计算机类/);
  assert.equal(m.group_line,i.source_line);
  assert.equal(audit[0][2],'groupOnly');
  assert.equal(displayText(m.admission_type),'');
  assert.equal(m.batch_id,'');
  assert.equal(i.plan_count,null);
  assert.equal(i.plan_count_status,'not-applicable');
  assert.equal(m.plan_count_status,'blank');
  assert.equal(m.plan_count,null);
});

test('1047 Henan biotech 04 remains one row with no link to either 102 candidate', () => {
  const { id, audit, institutions, majors } = build()[1];
  assert.equal(id,41);
  assert.equal(majors.length,1);
  assert.deepEqual(institutions.map(i => i.score_min),[488,486]);
  assert.deepEqual([majors[0].major_code,majors[0].score_min,majors[0].special_group],['04',493,'755569']);
  assert.match(majors[0].major_name,/生物技术/);
  assert.equal(majors[0].group_line,null);
  assert.equal(audit[0][2],'ambiguous');
  assert.equal(audit[0][3].length,2);
});

test('type, track, batch, institution and group evidence are never guessed', () => {
  for (const change of [{ admission_type:'护理类' }, { subject_category:'历史类' }, { batch_name:'其他' },
    { group_name:'' }, { group_subject:'不限' }, { group_status:'absent', special_group:null },
    { special_group:'0000' }, { school_id:1047 }]) {
    const input = structuredClone(fixture.slice(0,2));
    Object.assign(input[1].row,change);
    assert.equal(build(input)[0].majors[0].group_line,null);
  }
  const typed = structuredClone(fixture);
  typed.at(-1).row.admission_type = '护理类';
  const { majors:[m], institutions } = build(typed)[1];
  assert.equal(m.group_line,institutions[1].source_line);
});

test('status flags survive serialization, including numeric zero and missing rank', () => {
  const input = structuredClone(fixture.slice(0,2));
  Object.assign(input[1].row,{ rank_min:null, rank_min_status:'suppressed', major_code:'00A' });
  const m = build(input)[0].majors[0];
  assert.deepEqual([m.rank_min,m.rank_min_status,m.major_code],[null,'suppressed','00A']);
  for (const status of ['blank','not-applicable','suppressed','numeric']) assert.equal(displayedNumber(0,status),null);
  assert.equal(displayedNumber(0,'zero'),0);
});

test('multiset detects equal-length replacement and expansion from repeated candidates', () => {
  const [a,b] = build().flatMap(p => p.majors.map(majorKey));
  const counts = ids => {
    const set = new Map();
    for (const id of ids) increment(set,id);
    return set;
  };
  assertSameRows(counts([a,b]),counts([b,a]));
  assert.throws(() => assertSameRows(counts([a,b]),counts([a,a])));
  assert.throws(() => assertSameRows(counts([a,b]),counts([a,b,b])));
});

test('unstable partitions require a complete repair matching the original count', () => {
  const meta = { status:'unstable', dataset:'province', school_id:140, year:2026, num_found:2 };
  const repair = { ...meta, status:'complete', unique:2, original_num_found:2 };
  validatePartition(meta, repair);
  assert.throws(() => validatePartition(meta));
  assert.throws(() => validatePartition(meta,{ ...repair, unique:1 }));
  assert.throws(() => validatePartition(meta,{ ...repair, status:'partial' }));
  assert.throws(() => build([{ line:1,row:{ ...fixture[0].row,year:2025 } }]));
});

test('oversized shards split by school, keeping both datasets together', () => {
  const p = { id:22, schools:{}, strings:new Map(), institutions:[], majors:[] };
  for (let n=1;n<=100;n++) {
    p.schools[n] = 'school' + n;
    p.institutions.push([n]);
    p.majors.push([n],[n]);
  }
  const files = splitProvince(p,800);
  assert.ok(files.length>1);
  assert.equal(new Set(files.flatMap(f => f.schoolIds)).size,100);
  for (const f of files) {
    const shard = JSON.parse(f.body);
    assert.ok(f.bytes<=800);
    assert.deepEqual(shard.majors,shard.institutions.flatMap(row => [row,row]));
  }
});
