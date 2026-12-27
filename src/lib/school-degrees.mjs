import { exact, schoolReader } from './school-projection.mjs';

export const degreeFields = {
  doctoral: ['first_level', 'professional_categories'],
  masters: ['first_level', 'professional_categories'],
  national_key: ['first_level', 'second_level'],
};

export function degreeGroups(entry, id) {
  if (typeof id !== 'string' || !/^Q[1-9][0-9]{0,15}$/.test(id)
    || !exact(entry, ['qid', 'schema_version', 'publication', 'school_verified', 'groups'])
    || entry.qid !== id || entry.schema_version !== 1 || entry.publication !== 'approved'
    || entry.school_verified !== true || !Array.isArray(entry.groups)
    || entry.groups.length < 1 || entry.groups.length > 3) return [];

  const groups = new Map();
  for (const group of entry.groups) {
    if (!exact(group, ['kind', 'school_qid', 'reviewed', 'year', 'counts'])
      || group.school_qid !== id || group.reviewed !== true
      || !Number.isInteger(group.year) || group.year < 1900 || group.year > new Date().getUTCFullYear()
      || typeof group.kind !== 'string' || !Object.hasOwn(degreeFields, group.kind)
      || groups.has(group.kind)) return [];
    const { counts, kind } = group;
    if (!counts || typeof counts !== 'object' || Array.isArray(counts) || !Object.keys(counts).length
      || Object.entries(counts).some(([key, n]) =>
        !degreeFields[kind].includes(key) || !Number.isSafeInteger(n) || n < 0)) return [];
    groups.set(kind, group);
  }
  return Object.keys(degreeFields).filter(kind => groups.has(kind)).map(kind => groups.get(kind));
}

const read = schoolReader('/data/school-degrees/v1/');
export async function schoolDegrees(id) {
  return degreeGroups(await read(id), id);
}
