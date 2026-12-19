import { decodeRows } from './gaokao.mjs';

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

let schoolProvinces: Promise<Record<string, number[]>> | undefined;

// A school only has records in some provinces. Load the side file once so the
// school entry can offer exactly the provinces that can return rows.
export function loadSchoolProvinces(): Promise<Record<string, number[]>> {
  schoolProvinces ??= fetch('/data/gaokao-2026/school-provinces.json')
    .then(response => {
      if (!response.ok) throw Error('HTTP ' + response.status);
      return response.json();
    })
    .then(body => body.schools as Record<string, number[]>)
    .catch(error => {
      schoolProvinces = undefined;
      throw error;
    });
  return schoolProvinces;
}

export async function loadProvince(p: Province, school: string, signal: AbortSignal): Promise<Data> {
  const files = p.files.filter(f => !school || !f.schoolIds || f.schoolIds.includes(school));
  const parts = await Promise.all(files.map(async ({ file }) => {
    const response = await fetch('/data/gaokao-2026/' + file, { signal });
    if (!response.ok) throw Error('HTTP ' + response.status);
    const shard = await response.json();
    if (shard.id !== p.id) throw Error('Province mismatch');
    return {
      institutions: decodeRows(shard, 'institutions', school) as Line[],
      majors: decodeRows(shard, 'majors', school) as Line[],
    };
  }));
  const sorted = (kind: keyof Data) => parts.flatMap(part => part[kind])
    .sort((a,b) => (b.score_min ?? -1) - (a.score_min ?? -1));
  return { institutions: sorted('institutions'), majors: sorted('majors') };
}
