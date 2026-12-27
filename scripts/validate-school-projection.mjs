// Validate an already approved snapshot without writing or fetching any data.
import { createHash } from 'node:crypto';
import { lstat, readFile, readdir } from 'node:fs/promises';
import { join } from 'node:path';
import { limit, parseProjection, validIndex } from '../src/lib/school-projection.mjs';

async function json(file) {
  const stat = await lstat(file);
  if (!stat.isFile() || stat.size > limit) throw Error('Expected a bounded regular file');
  const bytes = await readFile(file);
  return { value: parseProjection(bytes), hash: createHash('sha256').update(bytes).digest('hex') };
}

export async function validateProjection(path, entryOnly, check) {
  if (entryOnly) {
    const { value, hash } = await json(path);
    check(value, value?.qid);
    return { qid: value.qid, sha256: hash, file: value.qid + '-' + hash + '.json' };
  }
  const { value: index } = await json(join(path,'index.json'));
  if (!validIndex(index)) throw Error('Invalid school index');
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
