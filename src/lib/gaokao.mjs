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

// A major's group_line points at an institution source row, but source_line is
// only unique inside its batch/subject/special-group/admission-type scope.
// Never attach a branch-campus major (e.g. 马来西亚分校) to a same-numbered
// main-campus row from another group or admission type. Province and year are
// guaranteed by the single decoded shard passed in by gaokao-data.
export function findGroupInstitution(major, institutions = []) {
  if (!major || !major.group_line) return null;
  const meaningfulType = value => {
    const text = displayText(value);
    return text && text !== '-' ? text : '';
  };
  const majorType = meaningfulType(major.admission_type);
  const matches = institutions.filter((row) => {
    if (Number(row.school_id) !== Number(major.school_id)) return false;
    if (Number(row.source_line) !== Number(major.group_line)) return false;
    if (String(row.special_group ?? '') !== String(major.special_group ?? '')) return false;
    if (displayText(row.batch_name) !== displayText(major.batch_name)) return false;
    if (displayText(row.subject_category) !== displayText(major.subject_category)) return false;
    if (majorType && meaningfulType(row.admission_type) !== majorType) return false;
    return true;
  });
  return matches.length === 1 ? matches[0] : null;
}
