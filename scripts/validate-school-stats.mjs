import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateProjection } from './validate-school-projection.mjs';
import { statsRows } from '../src/lib/school-stats.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
export async function validateStats(path, entryOnly = false) {
  const { release } = JSON.parse(await readFile(join(root,'src/data/catalog.json'),'utf8'));
  const { ids } = JSON.parse(await readFile(join(root,'public/us-data',release,'manifest.json'),'utf8'));
  function check(value, id) {
    const rows = statsRows(value, id);
    if (!ids.includes(id) || !rows.length) throw Error('Unrecognized school or invalid statistics');
    return rows.length;
  }
  return validateProjection(path, entryOnly, check);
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
