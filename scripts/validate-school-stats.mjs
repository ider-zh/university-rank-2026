// Validate an already approved snapshot without writing or fetching any data.
import { createHash } from 'node:crypto';
import { lstat, readFile, readdir } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { limit, parseProjection, validIndex } from '../src/lib/school-projection.mjs';
import { statsRows } from '../src/lib/school-stats.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
async function json(file) {
  const stat = await lstat(file);
  if (!stat.isFile() || stat.size > limit) throw Error('Expected a bounded regular file');
  const bytes = await readFile(file);
  return { value: parseProjection(bytes), hash: createHash('sha256').update(bytes).digest('hex') };
}

export async function validateStats(path, entryOnly = false) {
  const { release } = JSON.parse(await readFile(join(root,'src/data/catalog.json'),'utf8'));
  const { ids } = JSON.parse(await readFile(join(root,'public/us-data',release,'manifest.json'),'utf8'));
  function check(value, id) {
    const rows = statsRows(value, id);
    if (!ids.includes(id) || !rows.length) throw Error('Unrecognized school or invalid statistics');
    return rows.length;
  }
  if (entryOnly) {
    const { value, hash } = await json(path);
    check(value, value?.qid);
    return { qid: value.qid, sha256: hash, file: value.qid + '-' + hash + '.json' };
  }
  const { value: index } = await json(join(path,'index.json'));
  if (!validIndex(index)) throw Error('Invalid statistics index');
  const schools = Object.entries(index.by_qid);
  if ((await readdir(path)).length !== schools.length + 1) throw Error('Unexpected file count');
  let rows = 0;
  for (const [id, expected] of schools) {
    const { value, hash } = await json(join(path,id + '-' + expected + '.json'));
    if (hash !== expected) throw Error('Incorrect digest for ' + id);
    rows += check(value, id);
  }
  return { schools: schools.length, rows };
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const single = process.argv[2] === '--entry';
  try {
    const path = single ? process.argv[3] : process.argv[2] ?? join(root,'public/data/school-stats/v1');
    console.log('School statistics:', await validateStats(path, single));
  } catch (error) {
    console.error(error instanceof SyntaxError ? 'Invalid statistics JSON' : error.message);
    process.exitCode = 1;
  }
}
