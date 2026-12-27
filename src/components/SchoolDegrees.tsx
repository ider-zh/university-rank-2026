import { Award, BookOpen, GraduationCap, LibraryBig } from 'lucide-react';
import { useEffect, useState } from 'react';
import { degreeFields, schoolDegrees } from '../lib/school-degrees.mjs';
import type { Language } from '../lib/gaokao-copy';

type Group = { kind: keyof typeof degreeFields; year: number; counts: Record<string, number> };
const icons = { doctoral: GraduationCap, masters: BookOpen, national_key: Award };
const labels: Record<string, string[]> = {
  title: ['学位授权与重点学科', 'Degree authorizations & key disciplines', '学位授与認可と重点学科'],
  doctoral: ['博士学位授权点', 'Doctoral authorizations', '博士号授与認可'],
  masters: ['硕士学位授权点', 'Master’s authorizations', '修士号授与認可'],
  national_key: ['国家重点学科', 'National key disciplines', '国家重点学科'],
  first_level: ['一级学科', 'First-level disciplines', '一級学科'],
  second_level: ['二级学科', 'Second-level disciplines', '二級学科'],
  professional_categories: ['专业学位类别', 'Professional degree categories', '専門職学位の区分'],
};
function unit(locale: Language, field: string, count: number) {
  const category = field === 'professional_categories';
  if (locale === 'zh') return '个';
  if (locale === 'ja') return category ? '区分' : '分野';
  return category ? (count === 1 ? 'category' : 'categories') : (count === 1 ? 'discipline' : 'disciplines');
}

export default function SchoolDegrees({ id, locale }: { id: string; locale: Language }) {
  const [snapshot, setSnapshot] = useState<{ id: string; groups: Group[] }>();
  useEffect(() => {
    let active = true;
    schoolDegrees(id).then(groups => {
      if (active) setSnapshot({ id, groups });
    });
    return () => { active = false; };
  }, [id]);
  if (snapshot?.id !== id || !snapshot.groups.length) return null;
  const i = { zh: 0, en: 1, ja: 2 }[locale];
  const label = (key: string) => labels[key][i];
  return <section id="degrees" data-school-section={label('title')} aria-labelledby="degrees-heading" className="border-t border-line py-9">
    <h2 id="degrees-heading" className="mb-4 text-lg font-semibold">
      <LibraryBig className="school-icon" aria-hidden="true" />{label('title')}
    </h2>
    <div className="degree-grid">
      {snapshot.groups.map(({ kind, year, counts }) => {
        const Icon = icons[kind];
        return (
          <div className={"degree-group degree-" + kind} key={kind}>
            <h3><Icon size={18} aria-hidden="true" />{label(kind)}</h3>
            <p>{kind === 'national_key'
              ? [year + ' 年评选', 'Designated in ' + year, year + '年選定'][i]
              : ['截至 ' + year + ' 年', 'As of ' + year, year + '年時点'][i]}</p>
            <dl>{degreeFields[kind].filter(field => Object.hasOwn(counts, field)).map(field =>
              <div key={field}>
                <dt>{label(field)}</dt>
                <dd><span className="display">{counts[field].toLocaleString(locale)}</span> {unit(locale, field, counts[field])}</dd>
              </div>)}</dl>
          </div>
        );
      })}
    </div>
  </section>;
}
