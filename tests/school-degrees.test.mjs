import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm, writeFile, rename } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import Ajv from 'ajv';
import { validateDegrees } from '../scripts/validate-school-degrees.mjs';
import { degreeGroups } from '../src/lib/school-degrees.mjs';
import { externalRank } from '../src/lib/external-rank.mjs';

const id = 'Q16952';
const group = (kind, counts) => ({ kind, counts, school_qid: id, reviewed: true, year: 2023 });
const record = {
  schema_version: 1, qid: id, publication: 'approved', school_verified: true,
  groups: [group('national_key', { second_level: 0 }), group('masters', { professional_categories: 0 }),
    group('doctoral', { first_level: 12 })],
};

test('degree groups preserve zeros, missing fields and canonical order', () => {
  assert.deepEqual(degreeGroups(record, id), [...record.groups].reverse());
  assert.deepEqual(degreeGroups(record, 'Q16955'), []);
  for (const patch of [{ school_verified: false }, { publication: 'candidate' }, { groups: [] },
    { schema_version: 2 }, { evidence: 'private' }, { groups: [...record.groups.slice(1),record.groups[1]] }]) {
    assert.deepEqual(degreeGroups({ ...record, ...patch }, id), []);
  }
  for (const patch of [{ kind: ['masters'] }, { kind: 'unknown' }, { school_qid: 'Q16955' }, { reviewed: 1 },
    { year: 1899 }, { year: 9999 }, { year: '2024' }, { year: 2023.5 }, { source: 0 }, { counts: {} },
    { counts: { professional_categories: 3 } }, { counts: [] }, { counts: null },
    ...[null, undefined, false, -1, 0.5, '0', NaN, 2 ** 53].map(first_level => ({ counts: { first_level } }))]) {
    assert.deepEqual(degreeGroups({ ...record, groups: [{ ...record.groups[0], ...patch },record.groups[1]] }, id), []);
  }
  assert.deepEqual(degreeGroups({ ...record, groups: [group('masters',{ second_level: 3 })] }, id), []);
});

test('single file and release validation bind school, bytes, index and allowed fields', async t => {
  const path = await mkdtemp(join(tmpdir(), 'degree-test-'));
  t.after(() => rm(path, { recursive: true, force: true }));
  const schema = JSON.parse(await readFile('schemas/school-degrees-v1.schema.json'));
  const valid = new Ajv().compile(schema);
  assert.ok(valid(record));
  assert.ok(!valid({ ...record, candidate: true }));
  const file = join(path, 'entry.json');
  const raw = JSON.stringify(record);
  for (const bad of [raw.replaceAll(id, 'Q13371'), raw.replace('"reviewed"', '"review\\u0065d":false,"reviewed"')]) {
    await writeFile(file, bad);
    await assert.rejects(validateDegrees(file, true));
  }
  await writeFile(file, raw);
  const { sha256, file: name } = await validateDegrees(file, true);
  const index = { schema_version: 1, by_qid: { [id]: sha256 } };
  assert.ok(valid(index));
  await rename(file, join(path, name));
  await writeFile(join(path, 'index.json'), JSON.stringify(index));
  assert.deepEqual(await validateDegrees(path), { schools: 1, rows: 3 });
  await writeFile(join(path, name), raw + '\n');
  await assert.rejects(validateDegrees(path), /digest/);
  await writeFile(join(path, 'index.json'), JSON.stringify(index).replace('"by_qid"', '"by_qid":{},"by_qid"'));
  await assert.rejects(validateDegrees(path), /Repeated/);
});

test('external rankings only move explicit dates with an intact rank', () => {
  for (const [rank, shown, year] of [
    ['2025年101–150','101–150','2025'], ['并列 9 名（2024年）','并列 9 名','2024'],
    ['1201+名（2022）','1201+名','2022'], ['601–800 (2023)','601–800','2023'],
    ['50= (2025)','50=','2025'], ['=292 (2023)','=292','2023'],
    ['51 (tie) (2024)','51 (tie)','2024'], ['451名（2024-2025）','451名','2024-2025'],
  ]) {
    for (const field of [null, year]) {
      assert.deepEqual(externalRank({ rank, year: field }), { rank: shown, year });
    }
    assert.deepEqual(externalRank({ rank, year: '2019' }), { rank, year: '2019' });
  }
  for (const rank of ['1959','2091 (tie)','=2025','2024–2025','2025年','13 (2021) (2022)',
    '2021年13（2024）','6 (2020-2025)','7 (2020, 2021)','2025 (tie)','13 (2021]']) {
    for (const year of [null,'2025','25/26']) assert.deepEqual(externalRank({ rank, year }), { rank, year });
  }
});
