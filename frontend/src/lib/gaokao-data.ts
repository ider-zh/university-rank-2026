import { read, type Site } from './site';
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
export type Year = string;
export type Catalog = Record<Year, Province[]>;
export async function loadProvince(
  site: Site,
  year: Year,
  p: Province,
  school: string,
  title: string,
  signal: AbortSignal
): Promise<Data> {
  const files = p.files.filter((f) => !f.schoolIds || f.schoolIds.includes(school));
  const parts = await Promise.all(
    files.map(async ({ file }) => {
      const shard = await read<{ id:number; schools:Record<string,string> }>(site, 'gaokao/' + year + '/' + file, signal);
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

export async function schoolCatalog(site: Site, school: string, signal: AbortSignal): Promise<Catalog> {
  const entries = await Promise.all(site.years.map(async year => {
    const base = 'gaokao/' + year + '/';
    const {schools} = await read<{schools:Record<string,number[]>}>(site, base + 'school-provinces.json', signal);
    const available = schools[school];
    if (!available?.length) return [year, []];
    const body = await read<{year:number; provinces:Province[]}>(site, base + 'index.json', signal);
    if (Number(body.year) !== year) throw Error('Year mismatch');
    return [year, body.provinces.filter(p => available.includes(p.id))];
  }));
  return Object.fromEntries(entries);
}
