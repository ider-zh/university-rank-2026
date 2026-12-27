import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validateProjection } from './validate-school-projection.mjs';
import { degreeGroups } from '../src/lib/school-degrees.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
export async function validateDegrees(path, entryOnly = false) {
  const { release } = JSON.parse(await readFile(join(root,'src/data/catalog.json'),'utf8'));
  const { universities } = JSON.parse(await readFile(join(root,'public/data',release,'ranking.json'),'utf8'));
  const ids = universities.filter(u => u.countryCode === 'CN').map(u => u.id);
  function check(value, id) {
    const rows = degreeGroups(value, id);
    if (!ids.includes(id) || !rows.length) throw Error('Unrecognized school or invalid degrees');
    return rows.length;
  }
  return validateProjection(path, entryOnly, check);
}
if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const single = process.argv[2] === '--entry';
  try {
    const path = single ? process.argv[3] : process.argv[2] ?? join(root,'public/data/school-degrees/v1');
    console.log('School degrees:', await validateDegrees(path, single));
  } catch (error) {
    console.error(error instanceof SyntaxError ? 'Invalid degrees JSON' : error.message);
    process.exitCode = 1;
  }
}
