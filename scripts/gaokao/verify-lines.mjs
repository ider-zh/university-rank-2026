import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { columns, decodeRows, displayedNumber, displayText, groupName } from '../../src/lib/gaokao.mjs';
import { assertSameRows, increment, majorKey } from './groups.mjs';

export const output = fileURLToPath(new URL('../../public/data/gaokao-2026/', import.meta.url));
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
      for (const kind of Object.keys(columns)) {
        const totals = stats[kind] ??= { rows: 0, grouped: 0, unnamed: 0, missingRank: 0, plans: 0, missingType: 0, missingCode: 0, missingCategory: 0 };
        for (const row of decodeRows(shard, kind)) {
          assert.ok(row.school);
          assert.ok(displayedNumber(row.score_min, row.score_min_status) > 0);
          assert.notEqual(row.rank_min, 0);
          if (kind === 'institutions') ids.add(row.school_id);
          schools[kind].add(row.school_id);
          counts[kind]++;
          totals.rows++;
          if (row.group_status === 'present') {
            totals.grouped++;
            if (!groupName(row)) totals.unnamed++;
          }
          if (displayedNumber(row.rank_min, row.rank_min_status) === null) totals.missingRank++;
          if (displayedNumber(row.plan_count, row.plan_count_status) !== null) totals.plans++;
          if (!displayText(row.admission_type)) totals.missingType++;
          if (kind === 'majors') {
            increment(after, majorKey(row));
            if (!displayText(row.major_code)) totals.missingCode++;
            if (!displayText(row.category)) totals.missingCategory++;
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
  assert.equal(stats.institutions.rows, 159818);
  assert.equal(stats.majors.rows, 406027);
  assert.equal(schools.institutions.size, 2809);
  assert.equal(schools.majors.size, 2721);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await verify(JSON.parse(await readFile(join(output, 'index.json'), 'utf8')));
}
