import { decodeRows } from '../../contracts/gaokao.mjs';

export interface Province {
  id: number;
  name: string;
  schools: number;
  majors: number;
  institutions: number;
  files: { file: string; schoolIds?: string[] }[];
}

export interface Line {
  school_id: number;
  school: string;
  subject_category: string;
  batch_name: string;
  admission_type: string;
  special_group: string;
  group_name: string;
  group_status: string;
  group_subject: string;
  score_min: number | null;
  score_min_status: string;
  rank_min: number | null;
  rank_min_status: string;
  major_name?: string;
  major_code?: string;
  category?: string;
  discipline?: string;
  major_subject?: string;
  source_line: number;
  group_line?: number;
}
export type Data = { institutions: Line[]; majors: Line[] };
export type Year = '2025' | '2026';
export type Catalog = Record<Year, Province[]>;
const schoolProvinces = new Map<Year, Promise<Record<string, number[]>>>();

// A school only has records in some provinces. Load the side file once so the
// school entry can offer exactly the provinces that can return rows.
export function loadSchoolProvinces(year: Year): Promise<Record<string, number[]>> {
  let pending = schoolProvinces.get(year);
  if (!pending) {
    pending = fetch(`/data/gaokao-${year}/school-provinces.json`)
      .then((response) => {
        if (!response.ok) throw Error('HTTP ' + response.status);
        return response.json();
      })
      .then((body) => body.schools as Record<string, number[]>)
      .catch((error) => {
        schoolProvinces.delete(year);
        throw error;
      });
    schoolProvinces.set(year, pending);
  }
  return pending;
}

export async function loadProvince(
  year: Year,
  p: Province,
  school: string,
  title: string,
  signal: AbortSignal
): Promise<Data> {
  const files = p.files.filter((f) => !f.schoolIds || f.schoolIds.includes(school));
  const parts = await Promise.all(
    files.map(async ({ file }) => {
      const response = await fetch(`/data/gaokao-${year}/` + file, { signal });
      if (!response.ok) throw Error('HTTP ' + response.status);
      const shard = await response.json();
      if (shard.id !== p.id || shard.schools[school] !== title) throw Error('School or province mismatch');
      return {
        institutions: decodeRows(shard, 'institutions', school) as Line[],
        majors: decodeRows(shard, 'majors', school) as Line[],
      };
    })
  );
  const sorted = (kind: keyof Data) =>
    parts.flatMap((part) => part[kind]).sort((a, b) => (b.score_min ?? -1) - (a.score_min ?? -1));
  return { institutions: sorted('institutions'), majors: sorted('majors') };
}

export const years: Year[] = ['2026', '2025'];
export async function schoolCatalog(school: string): Promise<Catalog> {
  const entries = await Promise.all(
    years.map(async (year) => {
      const available = (await loadSchoolProvinces(year))[school];
      if (!available?.length) return [year, []];
      const response = await fetch('/data/gaokao-' + year + '/index.json');
      if (!response.ok) throw Error('HTTP ' + response.status);
      const body = await response.json();
      if (String(body.year) !== year) throw Error('Year mismatch');
      return [year, body.provinces.filter((p: Province) => available.includes(p.id))];
    })
  );
  return Object.fromEntries(entries) as Catalog;
}
