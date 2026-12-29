import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const dir = pathToFileURL(resolve('public/data/gaokao-2025') + '/');
const index = JSON.parse(readFileSync(new URL('index.json', dir)));

function shards() {
  const out = [];
  for (const province of index.provinces) {
    const parts = province.files.map(file => JSON.parse(readFileSync(new URL(file.file, dir))));
    out.push({ province, parts });
  }
  return out;
}

test('2025 index carries the accepted whitelist totals for 31 provinces', () => {
  assert.equal(index.year, 2025);
  assert.equal(index.whitelistSha256, '6439159d643a9b3f59c68586cabe38bbd96d57d4fd0a6df7411c03f95bfc3da0');
  assert.equal(index.hashesSha256, '43a315a2a851a8f66fb7e977b96da3eacdaf00e9bb93acc7377fac28580831f3');
  assert.equal(index.provinces.length, 31);
  assert.equal(index.provinces.reduce((n, p) => n + p.institutions, 0), 177096);
  assert.equal(index.provinces.reduce((n, p) => n + p.majors, 0), 777901);
});

test('2025 shards keep row counts, unique source lines and valid group links', () => {
  const lines = new Set();
  let institutions = 0, majors = 0, groupLinks = 0;
  for (const { province, parts } of shards()) {
    const inst = new Map();
    for (const part of parts) {
      assert.equal(part.id, province.id);
      for (const row of part.institutions) {
        assert.ok(!lines.has(`i${row[0]}-${row[17]}-${province.id}`));
        lines.add(`i${row[0]}-${row[17]}-${province.id}`);
        inst.set(row[0] + ':' + row[17], row);
        institutions += 1;
      }
      for (const row of part.majors) {
        assert.ok(!lines.has(`m${row[0]}-${row[17]}-${province.id}`));
        lines.add(`m${row[0]}-${row[17]}-${province.id}`);
        majors += 1;
      }
    }
    for (const part of parts) {
      for (const row of part.majors) {
        const link = row[27];
        if (link === null) continue;
        const line = inst.get(row[0] + ':' + link);
        assert.ok(line, 'dangling group line');
        assert.equal(row[5], line[5]);
        assert.equal(row[9], line[9]);
        groupLinks += 1;
      }
    }
  }
  assert.equal(institutions, 177096);
  assert.equal(majors, 777901);
  assert.ok(groupLinks > 0);
});

test('school 2869 has 206 Sichuan rows and 290 nationally', () => {
  let sichuan = 0, total = 0;
  for (const { province, parts } of shards()) {
    for (const part of parts) {
      const hits = part.institutions.filter(row => row[0] === 2869).length;
      total += hits;
      if (province.name === '四川') sichuan += hits;
    }
  }
  assert.equal(sichuan, 206);
  assert.equal(total, 290);
});

test('2025-2026 trend stays unpublished until its denominators are verified', () => {
  assert.equal(existsSync('public/data/gaokao-trend/2025-2026'), false);
});
