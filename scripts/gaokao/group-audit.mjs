import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Recompute the 2025 and 2026 group-line denominators from independent group
// rows. The earlier 379,631 figure wrongly counted 214,590 no-group majors, so
// every layer here is split by source row identity before any comparison:
//   no group / single-major group / multi-major group -> unique line or not.
// An empty special_group is never aggregated into a group.
const root = fileURLToPath(new URL('../../', import.meta.url));
const data = path.join(root, 'public/data');
const outFile = path.join(root, 'reports/gaokao-trend-2025/group-audit.json');

const FIELD = {
  school: 0, subject: 1, batch: 2, type: 4, group: 5, status: 6, name: 7,
  requirement: 8, codes: 9, first: 10, score: 11, line: 17,
};
const NONE = '';
const str = (shard, v) => v === null || v === undefined ? NONE : (shard.strings[v] ?? NONE);
const key5 = (school, province, batch, subject, group) => [school, province, batch, subject, group].join('\u0001');
const key6 = (school, province, batch, subject, group, name) => key5(school, province, batch, subject, group) + '\u0001' + name;
const hasGroup = (shard, row) => str(shard, row[FIELD.status]) === 'present' &&
  str(shard, row[FIELD.group]) !== NONE && str(shard, row[FIELD.group]) !== '0';
const hasValue = (shard, row) => Number.isFinite(row[FIELD.score]) && row[FIELD.score] > 0;
const typeOf = (shard, row) => {
  const value = str(shard, row[FIELD.type]);
  return value && value !== '-' ? value : NONE;
};
const reqOf = (shard, row) => str(shard, row[FIELD.codes]) + '|' + str(shard, row[FIELD.first]);

function auditYear(year) {
  const index = JSON.parse(fs.readFileSync(path.join(data, `gaokao-${year}/index.json`), 'utf8'));
  const counts = {
    majors: 0, institutions: 0, groupRows: 0,
    noGroup: 0, singleMajorGroup: 0, multiMajorGroup: 0,
    multiUnique: 0, multiAmbiguous: 0, multiMissing: 0, multiValueMissing: 0,
    strictSameType: 0, strictEqual: 0, strictHigher: 0, strictLower: 0,
    strictMismatch: 0, strictTypeMissing: 0,
    singleUnique: 0, singleEqual: 0, singleHigher: 0, singleLower: 0,
    singleTypeMissing: 0, singleAmbiguous: 0, singleMissing: 0,
  };
  const reasons = {};
  const examples = { equal: [], higher: [], lower: [], ambiguous: [], typeMissing: [] };
  for (const province of index.provinces) {
    for (const file of province.files) {
      const shard = JSON.parse(fs.readFileSync(path.join(data, `gaokao-${year}`, file.file), 'utf8'));
      const groups = new Map();
      const groupSize = new Map();
      for (const row of shard.institutions) {
        counts.institutions += 1;
        if (!hasGroup(shard, row)) continue;
        counts.groupRows += 1;
        const name = str(shard, row[FIELD.name]);
        const k6 = key6(row[FIELD.school], province.id, str(shard, row[FIELD.batch]), str(shard, row[FIELD.subject]), str(shard, row[FIELD.group]), name);
        if (!groups.has(k6)) groups.set(k6, []);
        groups.get(k6).push(row);
      }
      for (const row of shard.majors) {
        counts.majors += 1;
        if (!hasGroup(shard, row)) { counts.noGroup += 1; continue; }
        const k5 = key5(row[FIELD.school], province.id, str(shard, row[FIELD.batch]), str(shard, row[FIELD.subject]), str(shard, row[FIELD.group]));
        groupSize.set(k5, (groupSize.get(k5) || 0) + 1);
      }
      for (const row of shard.majors) {
        if (!hasGroup(shard, row)) continue;
        const k5 = key5(row[FIELD.school], province.id, str(shard, row[FIELD.batch]), str(shard, row[FIELD.subject]), str(shard, row[FIELD.group]));
        const size = groupSize.get(k5) || 1;
        const name = str(shard, row[FIELD.name]);
        const k6 = key6(row[FIELD.school], province.id, str(shard, row[FIELD.batch]), str(shard, row[FIELD.subject]), str(shard, row[FIELD.group]), name);
        const candidates = groups.get(k6) || [];
        const type = typeOf(shard, row);
        const req = reqOf(shard, row);
        const sameReq = candidates.filter(line => reqOf(shard, line) === req);
        const sameType = sameReq.filter(line => type && typeOf(shard, line) === type);
        const valued = sameType.filter(line => hasValue(shard, line));
        const sample = { school: row[FIELD.school], province: province.id, batch: str(shard, row[FIELD.batch]), subject: str(shard, row[FIELD.subject]), group: str(shard, row[FIELD.group]), name, score: row[FIELD.score], line: row[FIELD.line] };
        if (size === 1) {
          counts.singleMajorGroup += 1;
          // A single-major group's institution row is still an independent line,
          // but it can never prove a group-level trend, so it is reported apart.
          if (!type) counts.singleTypeMissing += 1;
          else if (valued.length === 1) {
            const diff = row[FIELD.score] - valued[0][FIELD.score];
            counts.singleUnique += 1;
            counts[diff === 0 ? 'singleEqual' : diff > 0 ? 'singleHigher' : 'singleLower'] += 1;
          } else if (sameType.length > 1) counts.singleAmbiguous += 1;
          else counts.singleMissing += 1;
          continue;
        }
        counts.multiMajorGroup += 1;
        if (!type) {
          counts.strictTypeMissing += 1;
          if (examples.typeMissing.length < 5) examples.typeMissing.push(sample);
          continue;
        }
        if (sameType.length > 1) { counts.multiAmbiguous += 1; reasons['ambiguous-group-line'] = (reasons['ambiguous-group-line'] || 0) + 1; if (examples.ambiguous.length < 5) examples.ambiguous.push(sample); continue; }
        if (sameType.length === 0) { counts.multiMissing += 1; reasons['no-group-line'] = (reasons['no-group-line'] || 0) + 1; continue; }
        if (!hasValue(shard, valued[0])) { counts.multiValueMissing += 1; reasons['group-line-without-value'] = (reasons['group-line-without-value'] || 0) + 1; continue; }
        counts.multiUnique += 1;
        const diff = row[FIELD.score] - valued[0][FIELD.score];
        counts.strictSameType += 1;
        const label = diff === 0 ? 'strictEqual' : diff > 0 ? 'strictHigher' : 'strictLower';
        counts[label] += 1;
        if (examples[label === 'strictEqual' ? 'equal' : label === 'strictHigher' ? 'higher' : 'lower'].length < 5) examples[label === 'strictEqual' ? 'equal' : label === 'strictHigher' ? 'higher' : 'lower'].push({ ...sample, groupLine: valued[0][FIELD.score] });
      }
    }
  }
  // Reconciliation of the major rows only.
  const reconciled = counts.noGroup + counts.singleMajorGroup + counts.multiMajorGroup;
  const multiReconciled = counts.multiUnique + counts.multiAmbiguous + counts.multiMissing + counts.multiValueMissing + counts.strictTypeMissing;
  return { year, ...counts, reasons, examples, reconciled, multiReconciled, reconciledOk: reconciled === counts.majors, multiOk: multiReconciled === counts.multiMajorGroup };
}

function pairDiff() {
  const dir = path.join(root, 'reports/gaokao-trend-2025');
  const read = name => fs.readFileSync(path.join(dir, name), 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line));
  const exact = read('pairs.jsonl');
  const norm = read('pairs-normalized.jsonl');
  const key = p => `${p.school_id}|${p.province}|${p.source_line}`;
  const exactKeys = new Set(exact.map(key));
  const normKeys = new Set(norm.map(key));
  const added = norm.filter(p => !exactKeys.has(key(p)));
  const lost = exact.filter(p => !normKeys.has(key(p)));
  const same = norm.filter(p => exactKeys.has(key(p)));
  return {
    exact: exact.length, normalized: norm.length, intersection: same.length,
    added: added.length, lost: lost.length,
    addedExamples: added.slice(0, 10),
    lostExamples: lost,
  };
}

function collisions() {
  const dir = path.join(root, 'reports/gaokao-trend-2025');
  const norm = fs.readFileSync(path.join(dir, 'pairs-normalized.jsonl'), 'utf8').trim().split('\n').map(JSON.parse);
  return norm.filter(p => [446, 533, 534].includes(p.school_id) && p.province === 32).map(p => ({
    school: p.school_id, province: p.province, major: p.major_name, code: p.major_code,
    campus: p.campus, score2025: p.score_2025, score2026: p.score_2026, label: p.label,
  }));
}

const result = {
  generatedAt: new Date().toISOString(),
  y2026: auditYear('2026'),
  y2025: auditYear('2025'),
  pairs: pairDiff(),
  collisions: collisions(),
};
fs.writeFileSync(outFile, JSON.stringify(result, null, 2));
console.log(JSON.stringify({
  y2026: { majors: result.y2026.majors, noGroup: result.y2026.noGroup, single: result.y2026.singleMajorGroup, multi: result.y2026.multiMajorGroup },
  y2025: { majors: result.y2025.majors, noGroup: result.y2025.noGroup, single: result.y2025.singleMajorGroup, multi: result.y2025.multiMajorGroup },
  y2026ok: [result.y2026.reconciledOk, result.y2026.multiOk],
  y2025ok: [result.y2025.reconciledOk, result.y2025.multiOk],
  pairs: { exact: result.pairs.exact, normalized: result.pairs.normalized, intersection: result.pairs.intersection, added: result.pairs.added, lost: result.pairs.lost },
  collisions: result.collisions.length,
}, null, 1));
