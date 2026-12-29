import { dataPath } from './data-root.mjs';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { columns, decodeRows, displayedNumber, displayText, groupName } from '../../../../contracts/gaokao.mjs';
import { assertSameRows, increment, majorKey } from './groups.mjs';

export const output = dataPath('public/data/gaokao-2026/');
export const limit = 8_000_000;

export async function verify(index, before) {
  const after = new Map();
  assert.equal(index.year, 2026);
  assert.deepEqual(index.columns, columns);
  assert.equal(new Set(index.provinces.map(p => p.id)).size, 31);
  const stats = {};
  const schools = { institutions: new Set(), majors: new Set() };
  for (const p of index.provinces) {
    const ids = new Set();
    const counts = { institutions: 0, majors: 0 };
    for (const file of p.files) {
      const bytes = await readFile(join(output, file.file));
      assert.equal(bytes.length, file.bytes);
      assert.ok(bytes.length <= limit);
      const shard = JSON.parse(bytes);
      assert.equal(shard.id, p.id);
      if (p.files.length > 1) assert.deepEqual(file.schoolIds, Object.keys(shard.schools));
      const groupLines = new Map();
      for (const kind of Object.keys(columns)) {
        const totals = stats[kind] ??= {
          rows: 0, grouped: 0, absent: 0, unnamed: 0, missingRank: 0, plans: 0, missingType: 0,
          missingCode: 0, missingCategory: 0, missingDiscipline: 0, exact: 0, groupOnly: 0,
        };
        for (const row of decodeRows(shard, kind)) {
          assert.ok(row.school);
          assert.ok(displayedNumber(row.score_min, row.score_min_status) > 0);
          assert.notEqual(row.rank_min, 0);
          if (kind === 'institutions') {
            assert.ok(row.batch_id);
            ids.add(row.school_id);
            if (groupName(row)) groupLines.set(row.school_id + ':' + row.source_line, row);
          }
          schools[kind].add(row.school_id);
          counts[kind]++;
          totals.rows++;
          if (row.group_status === 'present') {
            totals.grouped++;
            if (!groupName(row)) totals.unnamed++;
          } else {
            assert.equal(row.group_status, 'absent');
            assert.ok(!row.group_line);
            totals.absent++;
          }
          if (displayedNumber(row.rank_min, row.rank_min_status) === null) {
            assert.equal(row.rank_min_status, 'not-applicable');
            assert.equal(row.rank_min, null);
            totals.missingRank++;
          }
          if (displayedNumber(row.plan_count, row.plan_count_status) !== null) totals.plans++;
          if (!displayText(row.admission_type)) totals.missingType++;
          if (kind === 'majors') {
            increment(after, majorKey(row));
            assert.equal(row.plan_count_status, 'blank');
            assert.equal(row.plan_count, null);
            assert.equal(row.batch_id, '');
            if (!displayText(row.admission_type)) assert.equal(row.admission_type, '-');
            if (row.group_line !== null) {
              const line = groupLines.get(row.school_id + ':' + row.group_line);
              assert.ok(line);
              for (const key of ['batch_name','subject_category','special_group','group_name','group_subject','group_subject_codes']) {
                assert.equal(row[key], line[key]);
              }
              if (row.admission_type === '-') totals.groupOnly++;
              else {
                assert.equal(row.admission_type, line.admission_type);
                totals.exact++;
              }
            }
            if (!displayText(row.major_code)) totals.missingCode++;
            if (!displayText(row.category)) totals.missingCategory++;
            if (!displayText(row.discipline)) totals.missingDiscipline++;
          }
        }
      }
    }
    assert.equal(ids.size, p.schools);
    assert.equal(counts.institutions, p.institutions);
    assert.equal(counts.majors, p.majors);
  }
  console.log(stats, schools.institutions.size, schools.majors.size);
  if (before) assertSameRows(before, after);
  assert.equal(after.size, 406027);
  assert.deepEqual(stats.institutions, {
    rows: 159818, grouped: 125606, absent: 34212, unnamed: 0, missingRank: 7044, plans: 42651,
    missingType: 0, missingCode: 0, missingCategory: 0, missingDiscipline: 0, exact: 0, groupOnly: 0,
  });
  assert.deepEqual(stats.majors, {
    rows: 406027, grouped: 191437, absent: 214590, unnamed: 0, missingRank: 2083, plans: 0,
    missingType: 364561, missingCode: 2787, missingCategory: 4598, missingDiscipline: 4598,
    exact: 12777, groupOnly: 170625,
  });
  assert.equal(schools.institutions.size, 2809);
  assert.equal(schools.majors.size, 2721);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await verify(JSON.parse(await readFile(join(output, 'index.json'), 'utf8')));
}
