import assert from 'node:assert/strict';
import { columns, decodeRows, displayText, groupName } from '../../../../contracts/gaokao.mjs';

export function increment(counts, key) {
  counts.set(key, (counts.get(key) ?? 0) + 1);
}

export function assertSameRows(before, after) {
  assert.equal(after.size, before.size, 'Different source key sets');
  for (const [key, count] of before) {
    assert.equal(after.get(key), count, key);
    assert.equal(count, 1, key);
  }
}

export function majorKey(row) {
  return 'parts/special/school-' + row.school_id + '/year-2026/rows.jsonl#' + row.source_line;
}

// Only consider lines from the current admission province and accepted year.
// A missing type can link a single group, never inherit that group's type.
export function linkGroups(p, year) {
  const shard = { ...p, strings: [...p.strings.keys()] };
  // Sources encode no first-subject restriction as 0 (institution) or "" (major).
  const first = row => row.group_first_subject_code === '0' ? '' : row.group_first_subject_code;
  const groups = new Map();
  const key = row => JSON.stringify([row.school_id, p.id, year, row.batch_name, row.subject_category, row.special_group]);
  for (const row of decodeRows(shard, 'institutions')) {
    if (!groupName(row)) continue;
    const id = key(row);
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id).push(row);
  }
  const audit = [];
  const target = columns.majors.indexOf('group_line');
  decodeRows(shard, 'majors').forEach((row, index) => {
    if (!groupName(row)) return;
    const candidates = (groups.get(key(row)) ?? []).filter(line =>
      line.group_name === row.group_name && line.group_subject === row.group_subject &&
      line.group_subject_codes === row.group_subject_codes && first(line) === first(row));
    const type = displayText(row.admission_type);
    const matches = type ? candidates.filter(line => line.admission_type === type) : candidates;
    const status = !candidates.length ? 'none' : !matches.length ? 'mismatch' :
      matches.length > 1 ? 'ambiguous' : type ? 'exact' : 'groupOnly';
    if (matches.length === 1) p.majors[index][target] = matches[0].source_line;
    audit.push([row.school_id, row.source_line, status, candidates.map(c => c.source_line)]);
  });
  return audit;
}
