#!/usr/bin/env node
// Copies (or removes) the isolated school-profile fixtures under public/ so a
// local preview build can serve them at the production URL shape.
// Never touches real backend output: it refuses to overwrite files it did not stage.
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { dirname, join, resolve } from 'node:path';

const source = resolve(import.meta.dirname, '../../../frontend/tests/fixtures/school-profile-root/school-profiles');
const target = resolve(process.env.UNIRANK_DATA_ROOT ?? '.', 'public/school-profiles');
const manifest = join(target, '.fixtures.json');

if (process.argv.includes('--clean')) {
  if (!existsSync(manifest)) {
    console.log('no staged fixtures found');
    process.exit(0);
  }
  for (const file of JSON.parse(readFileSync(manifest, 'utf8')).files)
    rmSync(join(target, file), { force: true });
  rmSync(manifest, { force: true });
  const remaining = existsSync(target)
    ? readdirSync(target, { recursive: true }).filter((name) => String(name).includes('.'))
    : [];
  if (!remaining.length) rmSync(target, { recursive: true, force: true });
  console.log(
    remaining.length
      ? `fixture school-profiles removed; ${remaining.length} non-fixture file(s) left in place`
      : 'fixture school-profiles removed',
  );
  process.exit(0);
}

const staged = [];
const walk = (dir) => {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) walk(full);
    else staged.push(full.slice(source.length + 1).replace(/\\/g, '/'));
  }
};
walk(source);

if (existsSync(target) && !existsSync(manifest)) {
  const existing = readdirSync(target, { recursive: true });
  if (existing.length) {
    console.error('public/school-profiles holds files not staged by this script; refusing to overwrite');
    process.exit(1);
  }
}
for (const file of staged) {
  mkdirSync(dirname(join(target, file)), { recursive: true });
  cpSync(join(source, file), join(target, file));
}
writeFileSync(manifest, `${JSON.stringify({ files: staged }, null, 2)}\n`);
console.log(`staged ${staged.length} fixture profiles for local preview`);
