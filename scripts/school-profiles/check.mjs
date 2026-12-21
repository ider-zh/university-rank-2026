#!/usr/bin/env node
// Validates school-profile-v1 files and reports per-school coverage.
// Usage: node scripts/school-profiles/check.mjs [--root <dir>] [--release <id>]
//        [--ids Q13371,Q49088] [--out <file>]
import { readFileSync, existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { profileUrl, validateSchoolProfile } from '../../src/lib/school-profile.mjs';

const argv = process.argv.slice(2);
const arg = (name) => {
  const index = argv.indexOf(name);
  return index > -1 ? argv[index + 1] : undefined;
};
const root = resolve(process.cwd(), arg('--root') || process.env.SCHOOL_PROFILE_ROOT || 'public');
const release =
  arg('--release') ||
  JSON.parse(readFileSync(resolve(process.cwd(), 'src/data/catalog.json'), 'utf8')).release;
const ranking = JSON.parse(
  readFileSync(resolve(process.cwd(), `public/data/${release}/ranking.json`), 'utf8'),
).universities;
const ids = arg('--ids') ? arg('--ids').split(',').filter(Boolean) : ranking.map((u) => u.id);
const out = arg('--out');

const unknown = ids.filter((id) => !ranking.some((u) => u.id === id));
const report = {
  schemaVersion: 'school-profile-v1',
  release,
  root: relative(process.cwd(), root) || '.',
  checkedAt: new Date().toISOString(),
  total: ids.length,
  ok: 0,
  missing: [],
  invalid: [],
};
for (const qid of ids) {
  if (!/^Q[1-9]\d*$/.test(qid)) {
    report.invalid.push({ qid, issues: [{ code: 'invalid-qid', path: '', detail: qid }] });
    continue;
  }
  const file = join(root, profileUrl(release, qid).slice(1));
  if (!existsSync(file)) {
    report.missing.push(qid);
    continue;
  }
  let value;
  try {
    value = JSON.parse(readFileSync(file, 'utf8'));
  } catch (error) {
    report.invalid.push({ qid, issues: [{ code: 'parse-error', path: '', detail: error.message.slice(0, 120) }] });
    continue;
  }
  const result = validateSchoolProfile(value, { release, qid });
  if (result.ok) report.ok += 1;
  else report.invalid.push({ qid, issues: result.issues });
}

if (out) {
  const target = resolve(process.cwd(), out);
  mkdirSync(dirname(target), { recursive: true });
  writeFileSync(target, `${JSON.stringify(report, null, 2)}\n`);
}
console.log(
  `school-profiles: ${report.ok}/${report.total} valid, ${report.missing.length} missing, ${report.invalid.length} invalid · release ${release} · root ${report.root}`,
);
if (unknown.length) console.log(`not in catalog: ${unknown.slice(0, 10).join(', ')}`);
for (const entry of report.invalid.slice(0, 10))
  console.log(`  ${entry.qid}: ${entry.issues.map((i) => `${i.code}@${i.path}`).join(', ')}`);
if (report.invalid.length) process.exitCode = 1;