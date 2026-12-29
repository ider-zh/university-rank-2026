import { dataPath } from './data-root.mjs';
import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

// A school may sit in only a few of the 31 admission provinces. The province
// directory of a school has to offer exactly those, so ship the relation as a
// small side file next to the shards instead of loading every province.
export async function buildSchoolProvinces(output) {
  const index = JSON.parse(await readFile(join(output, 'index.json'), 'utf8'));
  const bySchool = new Map();
  for (const province of index.provinces) {
    for (const { file } of province.files) {
      const shard = JSON.parse(await readFile(join(output, file), 'utf8'));
      assert.equal(shard.id, province.id, file);
      for (const school of Object.keys(shard.schools || {})) {
        if (!bySchool.has(school)) bySchool.set(school, new Set());
        bySchool.get(school).add(province.id);
      }
    }
  }
  const schools = {};
  for (const id of [...bySchool.keys()].map(Number).sort((a, b) => a - b)) {
    schools[String(id)] = [...bySchool.get(String(id))].sort((a, b) => a - b);
  }
  const body = { version: index.version, year: index.year, schools };
  const bytes = JSON.stringify(body) + '\n';
  await writeFile(join(output, 'school-provinces.json'), bytes);
  return { schools: Object.keys(schools).length, bytes: Buffer.byteLength(bytes) };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const output = dataPath('public/data/gaokao-2026');
  console.log(await buildSchoolProvinces(output));
}
