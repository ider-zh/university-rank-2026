import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFile, mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { columns, encodeRow } from '../../src/lib/gaokao.mjs';
import { verify, output, limit } from './verify-lines.mjs';
import { buildSchoolProvinces } from './school-provinces.mjs';
import { increment, linkGroups } from './groups.mjs';
import { simplifyDisplay } from '../simplify-zh.mjs';

const version = 'gaokao-cn-20261219';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const lines = bytes => bytes.toString().trimEnd().split(/\r?\n/);
const readJson = async file => JSON.parse(await readFile(file, 'utf8'));
const kindFor = { province: 'institutions', special: 'majors' };
const records = { province: 'institution_province', special: 'major_special' };
const pinned = {
  'accepted-2026.paths': '5a89ebb18ca7c65b21f2290c5deaefe3e4df6be618a764998613a57ca574aec9',
  'accepted-2026.sha256': '7f6cfd81809d92683ea50e6220f21a5dec99fc35d6d394bd3caee24bc0bfef12',
  'schools.csv': 'a64ab9ffddd0337a47c77342ddc0aaa8ba7450ca78332323388275cbda34d332',
};

export function validatePartition(meta, repair) {
  if (repair) {
    assert.equal(meta.dataset, 'province');
    assert.equal(meta.status, 'unstable');
    assert.equal(repair.status, 'complete');
    assert.equal(repair.school_id, meta.school_id);
    assert.equal(repair.year, meta.year);
    assert.equal(repair.unique, repair.original_num_found);
    assert.equal(repair.unique, meta.num_found);
  } else {
    assert.ok(['complete', 'empty'].includes(meta.status));
    assert.equal(meta.unique, meta.num_found);
    if (meta.status === 'empty') assert.equal(meta.unique, 0);
  }
}

export function appendRow(provinces, row, dataset, school, title) {
  assert.ok(row.year === 2026 && row.source === 'gaokao.cn' && row.collection_batch === version);
  assert.ok(row.school_id === school && title && row.dataset === dataset && row.record_type === records[dataset]);
  const id = row.admission_province_id;
  assert.ok(Number.isInteger(id) && row.admission_province);
  if (!provinces.has(id)) {
    provinces.set(id, { id, name: row.admission_province, schools: {}, strings: new Map(), institutions: [], majors: [] });
  }
  const province = provinces.get(id);
  assert.equal(province.name, row.admission_province);
  province.schools[school] = title;
  const kind = kindFor[dataset];
  province[kind].push(encodeRow(row, columns[kind], province.strings));
}

// Split oversized provinces by a school hash so all of a school's rows stay together.
export function splitProvince(province, max = limit, prefix = '') {
  const { id, schools, strings, institutions, majors } = province;
  const body = JSON.stringify({ id, schools: simplifyDisplay(schools), strings: simplifyDisplay([...strings.keys()]), institutions, majors });
  const bytes = Buffer.byteLength(body);
  if (bytes <= max) {
    const file = prefix ? id + '-' + prefix + '.json' : id + '.json';
    return [{ file, body, bytes, ...(prefix && { schoolIds: Object.keys(schools) }) }];
  }
  assert.ok(Object.keys(schools).length > 1 && prefix.length < 64, 'Single school over size limit');
  const buckets = new Map();
  for (const [school, title] of Object.entries(schools)) {
    const key = digest(school).slice(0, prefix.length + 1);
    if (!buckets.has(key)) buckets.set(key, {});
    buckets.get(key)[school] = title;
  }
  return [...buckets].flatMap(([key, subset]) => splitProvince({
    id, strings, schools: subset,
    institutions: institutions.filter(([school]) => subset[school]),
    majors: majors.filter(([school]) => subset[school]),
  }, max, key));
}

async function build(root, verifyHash) {
  const batch = join(root, 'full/batches', version);
  const [paths, hashes, csv] = await Promise.all(Object.entries(pinned).map(async ([name, hash]) => {
    const bytes = await readFile(join(root, name));
    assert.equal(digest(bytes), hash, name);
    return lines(bytes);
  }));
  const titles = new Map(csv.slice(1).map(line => line.split(',')));
  assert.equal(titles.size, 3056);
  assert.equal(paths.length, 6112);
  assert.equal(paths.length, hashes.length);
  const provinces = new Map();
  const before = new Map();
  let repairs = 0;
  for (let offset = 0; offset < paths.length; offset += 12) {
    const chunks = await Promise.all(paths.slice(offset, offset + 12).map(async (path, index) => {
      const match = /^(parts\/(province|special)\/school-(\d+)\/year-2026)\/(repair\/)?rows\.jsonl$/.exec(path);
      assert.ok(match, path);
      const [, parent, dataset, id, repaired] = match;
      const hash = hashes[offset + index];
      assert.equal(hash.slice(64), ' *' + path);
      const folder = join(batch, parent);
      const meta = await readJson(join(folder, 'partition.json'));
      assert.ok(meta.year === 2026 && meta.dataset === dataset && meta.school_id === Number(id));
      const repair = repaired ? await readJson(join(folder, 'repair/repair.json')) : null;
      validatePartition(meta, repair);
      if (repair) repairs++;
      const bytes = await readFile(join(batch, path));
      if (verifyHash) assert.equal(digest(bytes), hash.slice(0, 64), path);
      return { bytes, id, dataset, meta, path };
    }));
    for (const { bytes, id, dataset, meta, path } of chunks) {
      const seen = new Set();
      for (const line of bytes.length ? lines(bytes) : []) {
        const row = JSON.parse(line);
        assert.ok(row.dedup_key && !seen.has(row.dedup_key));
        seen.add(row.dedup_key);
        row.source_line = seen.size;
        if (dataset === 'special') increment(before, path + '#' + row.source_line);
        appendRow(provinces, row, dataset, Number(id), titles.get(id));
      }
      assert.equal(seen.size, meta.num_found);
    }
    if (offset % 600 === 0) console.log('Partitions', offset, '/', paths.length);
  }
  assert.equal(repairs, 90);
  const index = {
    version, year: 2026, generatedAt: new Date().toISOString(),
    whitelistSha256: pinned['accepted-2026.paths'], hashesSha256: pinned['accepted-2026.sha256'],
    columns, provinces: [],
  };
  await mkdir(output, { recursive: true });
  const auditDir = fileURLToPath(new URL('../../reports/gaokao-groups/', import.meta.url));
  await mkdir(auditDir, { recursive: true });
  const matches = {};
  for (const p of [...provinces.values()].sort((a, b) => a.id - b.id)) {
    const audit = linkGroups(p, index.year);
    for (const [, , status] of audit) matches[status] = (matches[status] || 0) + 1;
    await writeFile(join(auditDir, p.id + '.json'), JSON.stringify(audit));
    const files = [];
    for (const { body, ...file } of splitProvince(p)) {
      await writeFile(join(output, file.file), body);
      files.push(file);
    }
    index.provinces.push({
      id: p.id, name: p.name, schools: new Set(p.institutions.map(row => row[0])).size,
      institutions: p.institutions.length, majors: p.majors.length, files,
    });
  }
  console.log(matches);
  assert.deepEqual(matches, { exact: 12777, groupOnly: 170625, ambiguous: 745, mismatch: 6672, none: 618 });
  await verify(index, before);
  await writeFile(join(output, 'index.json'), JSON.stringify(index, null, 2) + '\n');
  console.log('School provinces', await buildSchoolProvinces(output));
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  await build(process.env.GAOKAO_ROOT || join(process.env.LOCALAPPDATA, 'gaokao-cn-run-641aeae75357'),
    process.argv.includes('--verify-hash'));
}
