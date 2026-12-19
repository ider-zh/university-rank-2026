// The column order and string dictionary are shared by the exporter and the browser.
const common = [
  'school_id', 'subject_category', 'batch_name', 'batch_id', 'admission_type', 'special_group', 'group_status',
  'group_name', 'group_subject', 'group_subject_codes', 'group_first_subject_code',
  'score_min', 'score_min_status', 'rank_min', 'rank_min_status', 'plan_count', 'plan_count_status', 'source_line',
];
const major = [
  'major_name', 'major_code', 'major_spe_id', 'major_special_id', 'major_subject',
  'major_subject_codes', 'major_first_subject_code', 'discipline', 'category', 'group_line',
];
export const columns = { institutions: common, majors: [...common, ...major] };
const literal = new Set(['school_id', 'score_min', 'rank_min', 'plan_count', 'major_spe_id', 'major_special_id', 'source_line', 'group_line']);

export function encodeRow(row, fields, strings) {
  return fields.map(key => {
    const value = key === 'category' ? row.raw.level3_name : key === 'discipline' ? row.raw.level2_name : row[key];
    if (literal.has(key)) return value ?? null;
    const str = String(value ?? '');
    if (!strings.has(str)) strings.set(str, strings.size);
    return strings.get(str);
  });
}

export function decodeRows(shard, kind, school = '') {
  const fields = columns[kind];
  return shard[kind].filter(row => !school || String(row[0]) === school).map(values => {
    /** @type {Record<string, any>} */
    const row = {};
    fields.forEach((key, i) => {
      row[key] = literal.has(key) ? values[i] : shard.strings[values[i]];
    });
    row.school = shard.schools[row.school_id];
    return row;
  });
}

export function displayedNumber(value, status) {
  if (status === 'zero' && value === 0) return 0;
  if (status === 'numeric' && Number.isFinite(value) && value !== 0) return value;
  return null;
}

export function displayText(value) {
  return value && !/^-+$/.test(value) ? value : '';
}

export function groupName(row) {
  return row.group_status === 'present' && row.special_group && row.special_group !== '0' ? displayText(row.group_name) : '';
}
