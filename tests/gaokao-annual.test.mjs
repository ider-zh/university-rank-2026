import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, writeFile, rm, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { buildYear } from '../backend/pipelines/admissions/gaokao/build-annual.mjs';
import { decodeRows } from '../contracts/gaokao.mjs';

const digest = b => createHash('sha256').update(b).digest('hex');

function sampleRow(year, dataset, school, pid, pname, score, lineTag, groupLine = null) {
  return {
    year, source: 'gaokao.cn', collection_batch: 'gaokao-cn-20261219', dataset,
    record_type: dataset === 'province' ? 'institution_province' : 'major_special',
    school_id: school, admission_province_id: pid, admission_province: pname,
    subject_category: '综合', batch_name: '本科批', batch_id: '1', admission_type: '普通类',
    special_group: '1', group_status: 'present', group_name: '专业组1', group_subject: '不限',
    group_subject_codes: '1', group_first_subject_code: '0',
    score_min: score, score_min_status: 'numeric', rank_min: 1000, rank_min_status: 'numeric',
    plan_count: 10, plan_count_status: 'numeric',
    major_name: dataset === 'special' ? '计算机类' : '',
    major_code: dataset === 'special' ? '0809' : '',
    major_spe_id: dataset === 'special' ? '10' : null,
    major_special_id: dataset === 'special' ? '20' : null,
    major_subject: dataset === 'special' ? '工学' : '',
    major_subject_codes: '', major_first_subject_code: '',
    discipline: dataset === 'special' ? '计算机类' : '',
    raw: { level2_name: '计算机类', level3_name: '本科' },
    group_line: groupLine,
    dedup_key: `${year}-${dataset}-${school}-${pid}-${lineTag}`,
  };
}

async function makeFixture(root, score = 650) {
  const batch = 'gaokao-cn-20261219';
  const year = 2024;
  const bdir = join(root, 'full', 'batches', batch);
  await mkdir(bdir, { recursive: true });
  await writeFile(join(root, 'schools.csv'), 'school_id,title\n101,测试甲大学\n102,测试乙大学\n');
  const specs = [
    { ds: 'province', school: 101, pid: 11, pname: '北京', status: 'complete', rows: [sampleRow(year, 'province', 101, 11, '北京', score, 'a'), sampleRow(year, 'province', 101, 11, '北京', 630, 'b')] },
    { ds: 'special', school: 101, pid: 11, pname: '北京', status: 'repaired', rows: [sampleRow(year, 'special', 101, 11, '北京', 645, 'm', 1)], origMetaUnique: 99 },
    { ds: 'province', school: 102, pid: 12, pname: '天津', status: 'empty', rows: [] },
    { ds: 'special', school: 102, pid: 12, pname: '天津', status: 'complete', rows: [sampleRow(year, 'special', 102, 12, '天津', 620, 'c', 1)] },
  ];
  const acceptedPaths = [], shaLines = [];
  for (const s of specs) {
    const dir = join(bdir, 'parts', s.ds, `school-${s.school}`, `year-${year}`);
    await mkdir(join(dir, 'repair'), { recursive: true });
    const rel = s.status === 'repaired'
      ? `parts/${s.ds}/school-${s.school}/year-${year}/repair/rows.jsonl`
      : `parts/${s.ds}/school-${s.school}/year-${year}/rows.jsonl`;
    const content = s.rows.map(r => JSON.stringify(r)).join('\n') + (s.rows.length ? '\n' : '');
    await writeFile(join(dir, rel.replace(`parts/${s.ds}/school-${s.school}/year-${year}/`, '')), content);
    const meta = { year, dataset: s.ds, school_id: s.school, status: s.status === 'repaired' ? 'unstable' : s.status,
      num_found: s.rows.length, unique: s.origMetaUnique ?? s.rows.length };
    await writeFile(join(dir, 'partition.json'), JSON.stringify(meta));
    if (s.status === 'repaired') {
      await writeFile(join(dir, 'repair', 'repair.json'), JSON.stringify({ status: 'complete', school_id: s.school, year, original_num_found: s.rows.length, unique: s.rows.length }));
    }
    acceptedPaths.push(rel);
    shaLines.push(`${digest(Buffer.from(content))}  ${rel}`);
  }
  await writeFile(join(root, `accepted-${year}.paths`), acceptedPaths.join('\n') + '\n');
  await writeFile(join(root, `accepted-${year}.sha256`), shaLines.join('\n') + '\n');
}

test('build-annual builds shards, verifies repair line counts, skips unchanged input, guards changed input', async () => {
  const root = await mkdtemp(join(tmpdir(), 'gk-annual-'));
  const processedRoot = join(root, 'processed');
  try {
    await makeFixture(root, 650);
    const opts = { root, processedRoot, batch: 'gaokao-cn-20261219', force: false, compareRef: null };
    const r1 = await buildYear(opts, 2024);
    assert.equal(r1.skipped, false);
    assert.deepEqual(r1.partitions, { total: 4, complete: 2, repaired: 1, empty: 1 });
    assert.equal(r1.counts.institutions, 2);
    assert.equal(r1.counts.majors, 2);

    const index = JSON.parse(await readFile(join(processedRoot, 'gaokao-2024', 'index.json'), 'utf8'));
    assert.equal(index.year, 2024);
    const shard = JSON.parse(await readFile(join(processedRoot, 'gaokao-2024', index.provinces[0].files[0].file), 'utf8'));
    const inst = decodeRows(shard, 'institutions');
    const maj = decodeRows(shard, 'majors');
    assert.equal(inst.length, 2);
    assert.deepEqual(inst.map(r => r.source_line), [1, 2]);
    assert.equal(inst[0].score_min, 650);
    assert.equal(maj.length, 1);
    assert.equal(maj[0].source_line, 1);
    assert.equal(maj[0].major_name, '计算机类');

    // Unchanged input -> skip
    const r2 = await buildYear(opts, 2024);
    assert.equal(r2.skipped, true);
    assert.equal(r2.reason, 'already_processed_same_fingerprint');

    // Changed input (re-write manifest sha for modified row) -> refuse without --force, succeed with --force
    const targetRel = 'parts/province/school-101/year-2024/rows.jsonl';
    const rows = [sampleRow(2024, 'province', 101, 11, '北京', 660, 'a'), sampleRow(2024, 'province', 101, 11, '北京', 630, 'b')];
    const content = rows.map(r => JSON.stringify(r)).join('\n') + '\n';
    await writeFile(join(root, 'full/batches/gaokao-cn-20261219', targetRel), content);
    const hashFile = join(root, 'accepted-2024.sha256');
    const newLines = (await readFile(hashFile, 'utf8')).trim().split('\n').map(l => l.endsWith(targetRel) ? `${digest(Buffer.from(content))}  ${targetRel}` : l);
    await writeFile(hashFile, newLines.join('\n') + '\n');

    await assert.rejects(() => buildYear(opts, 2024), /different input fingerprint/);
    const r3 = await buildYear({ ...opts, force: true }, 2024);
    assert.equal(r3.skipped, false);
    const index3 = JSON.parse(await readFile(join(processedRoot, 'gaokao-2024', 'index.json'), 'utf8'));
    const shard3 = JSON.parse(await readFile(join(processedRoot, 'gaokao-2024', index3.provinces[0].files[0].file), 'utf8'));
    assert.equal(decodeRows(shard3, 'institutions')[0].score_min, 660);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

