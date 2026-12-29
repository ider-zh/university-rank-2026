import assert from 'node:assert/strict';
import { readFileSync, readdirSync, writeFileSync } from 'node:fs';

const files = ['campus.mjs', 'gaokao.mjs', 'release.schema.json', 'school-profile-v1.schema.json', 'school-profile.mjs'];
const check = process.argv[2] === '--check';
assert(check || process.argv.length === 2, 'Usage: node sync-contracts.mjs [--check]');
for (const name of files) {
  const source = readFileSync('contracts/' + name);
  const copy = 'frontend/contracts/' + name;
  if (check) assert(source.equals(readFileSync(copy)), 'Contract drift: ' + name);
  else writeFileSync(copy, source);
}
assert.deepEqual(readdirSync('frontend/contracts').sort(), files);
console.log('Checked', files.length, 'frontend contracts');
