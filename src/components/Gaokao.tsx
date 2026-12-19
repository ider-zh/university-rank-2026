import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, ArrowLeft, ChevronDown, Search } from 'lucide-react';
import { labels, provinceNames, type Language } from '../lib/gaokao-copy';
import { loadProvince, loadSchoolProvinces, loadTrend, type Line, type Data, type Province, type Catalog, type Year, type TrendPair } from '../lib/gaokao-data';
import { displayedNumber, displayText, groupName } from '../lib/gaokao.mjs';
import { verifiedSchool } from './GaokaoLink';
import campusCodes from '../data/gaokao-campus-codes.json';

type CampusCode = { school_id: number; note: Record<Language, string>; basis: string; source: string };
const campusNotes = (schoolId?: number | string, locale: Language = 'zh') =>
  schoolId === undefined || schoolId === '' ? [] :
  (campusCodes as CampusCode[]).filter(c => String(c.school_id) === String(schoolId)).map(c => c.note[locale]);

type Props = { locale: Language; catalog: Catalog; schoolView: boolean };
type Change = (values: Record<string, string>, replace?: boolean) => void;
const years: Year[] = ['2026', '2025'];
// The 2025->2026 trend stays off until the group-line denominator is recomputed
// from independent group lines and accepted. Single-year lookups are unaffected.
const trendVerified = false;
const format = (n: number) => n.toLocaleString('en-US');
const name = (p: Province, locale: Language) => locale === 'en' ? provinceNames[p.id] : p.name;
const region = (p: Province, locale: Language) => name(p, locale) + (locale === 'zh' ? ' · ' : ' / ');
const path = (locale: Language) => '/' + locale + '/gaokao/';

function CampusNotes({ school, locale }: { school?: string; locale: Language }) {
  const notes = campusNotes(school, locale);
  if (!notes.length) return null;
  return <div className="g-campus">{notes.map(n => <p key={n}>{n}</p>)}</div>;
}

function Directory({ locale, catalog, school, available, year }: Props & { school: string; available?: number[]; year: Year }) {
  const t = labels(locale);
  const provinces = catalog[year];
  const pair = verifiedSchool(school);
  const list = available ? provinces.filter(p => available.includes(p.id)) : provinces;
  const suffix = year === '2025' ? '&year=2025' : '';
  return <div className="g-directory">
    <div className="g-intro">
      <div><p className="eyebrow">GAOKAO / {year}</p><h1 className="display">{pair ? pair.title + ' · ' : ''}{t.title}</h1>
        <p className="text-muted">{pair ? t.schoolProvinces : t.intro}</p></div>
      {!pair && <div className="g-figures">
        {[[provinces.length, t.province], [provinces.reduce((sum,p) => sum+p.majors,0), t.majors]].map(([n,label]) =>
          <div key={label}><strong className="display">{format(Number(n))}</strong><span>{label}</span></div>)}
      </div>}
    </div>
    <h2 className="g-heading">{pair ? t.province : t.directory}</h2>
    <CampusNotes school={pair?.school_id ? String(pair.school_id) : undefined} locale={locale}/>
    {!list.length ? <p className="g-message">{pair ? t.noProvinceForSchool : t.noData}</p> :
    <ul className="g-places">
      {list.map(p => <li key={p.id}>
        <a href={path(locale) + (pair ? 'school/?province=' + p.id + '&school=' + pair.school_id + suffix : '?province=' + p.id + suffix)}>
          <strong>{name(p,locale)}</strong><ArrowRight size={16} aria-hidden />
          {!pair && <span>{t.schools} {format(p.schools)}　{t.majors} {format(p.majors)}</span>}
        </a>
      </li>)}
    </ul>}
  </div>;
}

export default function Gaokao(props: Props) {
  const { locale, catalog, schoolView } = props;
  const t = labels(locale);
  const [query,setQuery] = useState<URLSearchParams | null>(null);
  useEffect(() => {
    const read = () => setQuery(new URLSearchParams(location.search));
    read();
    window.addEventListener('popstate', read);
    return () => window.removeEventListener('popstate', read);
  }, []);
  useEffect(() => {
    document.querySelectorAll<HTMLAnchorElement>('[data-locale-switch]').forEach(a => {
      const lang = a.pathname.split('/')[1] as Language;
      a.href = path(lang) + (schoolView ? 'school/' : '') + location.search;
    });
  }, [query, schoolView]);
  const change: Change = (values, replace) => {
    const next = new URLSearchParams(query ?? '');
    for (const [k,v] of Object.entries(values)) v ? next.set(k,v) : next.delete(k);
    history[replace ? 'replaceState' : 'pushState'](null,'','?' + next);
    setQuery(next);
  };
  const year: Year = query?.get('year') === '2025' ? '2025' : '2026';
  const provinces = catalog[year];
  const province = provinces.find(p => String(p.id) === query?.get('province'));
  const school = schoolView ? query?.get('school') || '' : '';
  const pair = schoolView ? verifiedSchool(school) : undefined;
  const schoolOnly = schoolView && !!school && !query?.has('province');
  const [available, setAvailable] = useState<number[] | null | undefined>(undefined);
  useEffect(() => {
    if (!schoolView || !pair) { setAvailable(undefined); return; }
    let live = true;
    setAvailable(undefined);
    loadSchoolProvinces(year)
      .then(map => { if (live) setAvailable(map[school] || []); })
      .catch(() => { if (live) setAvailable(null); });
    return () => { live = false; };
  }, [schoolView, school, pair?.school_id, year]);
  if (!query) return <section className="gaokao"><p role="status">{t.loading}</p><p className="g-note">{t.note}</p></section>;
  if (schoolOnly) return <section className="gaokao">
    {!pair ? <p className="g-message">{t.noSchool}</p> :
      available === undefined ? <p role="status">{t.loading}</p> :
      <Directory {...props} school={school} available={available ?? undefined} year={year}/>}
    <p className="g-note">{t.note}</p>
  </section>;
  return <section className="gaokao">
    {!query.has('province') ? <Directory {...props} school={school} year={year}/> :
      <>
        <nav className="g-crumbs">
          <a href={path(locale)}><ArrowLeft size={15} aria-hidden/>{t.directory}</a>
          {pair && <a href={path(locale) + 'school/?school=' + school + (year === '2025' ? '&year=2025' : '')}>{pair.title}</a>}
          {school && province && <a href={path(locale) + '?province=' + province.id + (year === '2025' ? '&year=2025' : '')}>{name(province,locale)}</a>}
        </nav>
        {!province || (schoolView && !/^[1-9]\d*$/.test(school)) ?
          <p className="g-message">{!province ? t.noData : t.noSchool}</p> :
          <ProvinceView {...props} key={province.id + '-' + school + '-' + year} {...{ province, query, school, change, available, year }}/>}
      </>}
    <p className="g-note">{t.note}</p>
  </section>;
}

type View = Props & { province: Province; query: URLSearchParams; school: string; change: Change; available?: number[] | null; year: Year };
function ProvinceView(props: View) {
  const { locale, catalog, province, school, query, change, available, year } = props;
  const t = labels(locale);
  const provinces = catalog[year];
  const choices = school && available
    ? provinces.filter(p => available.includes(p.id) || p.id === province.id)
    : provinces;
  const [data, setData] = useState<Data>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const [trend, setTrend] = useState<Map<string, TrendPair>>();
  useEffect(() => {
    const controller = new AbortController();
    loadProvince(year, province, school, controller.signal).then(setData)
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [province, school, attempt, year]);
  useEffect(() => {
    if (year !== '2026' || !trendVerified) { setTrend(undefined); return; }
    const controller = new AbortController();
    loadTrend(province.id, controller.signal).then(setTrend)
      .catch(() => { if (!controller.signal.aborted) setTrend(new Map()); });
    return () => controller.abort();
  }, [province.id, year]);
  const title = school ? (data?.institutions[0] || data?.majors[0])?.school : t.title;
  const pair = verifiedSchool(school);
  const options = useMemo(() => {
    const all = [...(data?.institutions || []), ...(data?.majors || [])];
    const values = (key: 'batch_name' | 'subject_category') => [...new Set(all.map(row => row[key]).filter(Boolean))];
    return { subject: values('subject_category'), batch: values('batch_name') };
  }, [data]);
  const reset = { page:'', majorPage:'', selected:'' };
  return <>
    <div className="g-title">
      <h1 className="display">{region(province,locale)}{title || pair?.title || t.school}</h1>
      {pair && <a href={`/${locale === 'ja' ? 'zh' : locale}/university/?id=${pair.qid}`}>{t.profile} ↗</a>}
      {data && <a href="#majors">{t.search} ↓</a>}
    </div>
    <CampusNotes school={school || (pair?.school_id ? String(pair.school_id) : undefined)} locale={locale}/>
    <div className="g-filters">
      <label>{t.province}
        <select value={province.id} onChange={e => change({ ...reset, province:e.target.value, subject:'', batch:'' })}>
          {choices.map(p => <option key={p.id} value={p.id}>{name(p,locale)}</option>)}
        </select>
      </label>
      <label>{t.year}<select value={year} onChange={e => change({ ...reset, subject:'', batch:'', year:e.target.value === '2026' ? '' : e.target.value })}>
        {years.filter(y => catalog[y]).map(y => <option key={y} value={y}>{y}</option>)}
      </select></label>
      {(['subject','batch'] as const).map(k => <label key={k}>{t[k]}
        <select value={query.get(k) || ''} onChange={e => change({ ...reset, [k]:e.target.value })}>
          <option value="">{t.all}</option>
          {options[k].map(v => <option key={v}>{v}</option>)}
        </select>
      </label>)}
      <button onClick={() => change({ ...reset, subject:'', batch:'', q:'', university:'' })}>{t.reset}</button>
    </div>
    {year === '2025' && <p className="g-help">{t.year2025}</p>}
    {failed ? <div className="g-message" role="alert">{t.error}
      <button className="ml-4 underline" onClick={() => { setFailed(false); retry(n => n+1); }}>{t.retry}</button></div> :
    !data ? <p className="g-message" role="status">{t.loading}</p> :
    !data.institutions.length && !data.majors.length ? <p className="g-message">{school ? t.noSchool : t.noData}</p> :
    <><Results {...props} data={data} major={false} trend={trend}/><Results {...props} data={data} major trend={trend}/></>}
  </>;
}

function Results({ locale, query, change, school, province, data, major, year, trend }: View & { data: Data; major: boolean; trend?: Map<string, TrendPair> }) {
  const t = labels(locale);
  const title = major ? t.search : t.lines;
  const anchor = major ? 'majors' : 'institutions';
  const field = major ? 'q' : 'university';
  const pageKey = major ? 'majorPage' : 'page';
  const text = query.get(field) || '';
  const keyword = text.trim().toLowerCase();
  const subject = query.get('subject'), batch = query.get('batch');
  const source = major ? data.majors : data.institutions;
  const rows = useMemo(() => source.filter(r =>
    (!subject || r.subject_category === subject) && (!batch || r.batch_name === batch) &&
    (!keyword || (major ? [r.major_name,r.category,r.discipline] : [r.school])
      .some(v => displayText(v)?.toLowerCase().includes(keyword)))), [source,subject,batch,keyword,major]);
  const size = 10;
  const pages = Math.ceil(rows.length / size);
  const page = Math.min(pages, Math.max(1, Math.floor(Number(query.get(pageKey))) || 1));
  function go(n: number) {
    change({ [pageKey]:String(n), ...(major ? { selected:'' } : {}) });
    document.getElementById(anchor)?.scrollIntoView();
  }
  const hidden = <span title={t.missing} aria-label={t.missing}>—</span>;
  const value = (v?: string) => displayText(v) || hidden;
  const number = (row: Line, key: 'score_min' | 'rank_min') => {
    const n = displayedNumber(row[key],row[key === 'score_min' ? 'score_min_status' : 'rank_min_status']);
    return n === null ? hidden : format(n);
  };
  const showSchool = !school || !major;
  const heading = major ? t.major : t.school;
  const search = major ? t.findMajor : t.findSchool;
  const linkedPairs = trendVerified && major && trend?.size ? rows.filter(r => trend.has(r.school_id + '-' + r.source_line)).length : 0;
  return <section className="g-results" id={anchor}>
    <div className="g-section">
      <h2>{title} <small aria-live="polite">{format(rows.length)} {t.records}</small></h2>
      {(major || !school) && <label className="g-search"><span className="sr-only">{search}</span>
        <Search size={17} aria-hidden/><input type="search" value={text} placeholder={search}
          onChange={e => change({ [field]:e.target.value, [pageKey]:'', ...(major ? { selected:'' } : {}) },true)}/>
      </label>}
    </div>
    {major && year === '2026' && linkedPairs > 0 && <p className="g-help">{t.trendNote}　{format(linkedPairs)} {t.trendCount}</p>}
    {!rows.length ? <p className="g-message">{major && school && !source.length ? t.noMajor : t.noMatches}</p> :
      <table className="g-table">
        <caption className="sr-only">{name(province,locale)} {year} {title}</caption>
        <thead><tr>
          <th scope="col">{heading}</th>
          <th scope="col" className="g-secondary">{t.subject} / {t.batch}</th>
          <th scope="col" className="g-secondary">{t.group} / {t.requirement}</th>
          <th scope="col" className="g-number">{t.score} ↓</th>
          <th scope="col" className="g-number">{t.rank}</th>
        </tr></thead>
        {rows.slice((page-1)*size,page*size).map(r => {
          const id = r.school_id + '-' + r.source_line;
          const expanded = major && query.get('selected') === id;
          const linked = expanded && r.group_line && data.institutions.find(i => i.school_id === r.school_id && i.source_line === r.group_line);
          const change2025 = trendVerified && major && year === '2026' ? trend?.get(id) : undefined;
          const diff = change2025 ? change2025[7] - change2025[5] : 0;
          const params = new URLSearchParams({ province:String(province.id), school:String(r.school_id), subject:r.subject_category, batch:r.batch_name });
          const schoolLink = school ? r.school : <a href={path(locale) + 'school/?' + params + (year === '2025' ? '&year=2025' : '')}>{r.school}</a>;
          const track = <>{value(r.subject_category)} · {value(r.batch_name)}<small>{t.type} {value(r.admission_type)}</small></>;
          const group = <>{groupName(r) || hidden}<small>{value(r.group_subject)}</small></>;
          return <tbody key={id}>
            <tr className="g-row">
              <th scope="row">
                {major && <button aria-expanded={expanded} onClick={() => change({ selected: expanded ? '' : id })}>
                  {value(r.major_name)} <ChevronDown size={15} aria-hidden/></button>}
                {showSchool && (major ? <small>{schoolLink}</small> : schoolLink)}
                {major && <small>{t.code} {value(r.major_code)} · {t.category} {value(r.category)}</small>}
              </th>
              <td className="g-secondary">{track}</td>
              <td className="g-secondary">{group}</td>
              <td className="g-score">{number(r,'score_min')}
                {change2025 && <small className={'g-trend ' + (diff > 0 ? 'up' : diff < 0 ? 'down' : 'same')}>{change2025[9] === 'g' ? t.trendGroupShort : t.trendShort} {diff > 0 ? '+' : ''}{diff}</small>}</td>
              <td>{number(r,'rank_min')}</td>
            </tr>
            <tr className="g-mobile"><td colSpan={5}>{track} · {t.group} {group}</td></tr>
            {expanded && <tr className="g-detail"><td colSpan={5}>
              <p>{t.major} · {t.requirement}　{value(r.major_subject)}</p>
              <p>{linked ? <>{t.groupLine}　{groupName(linked)} · {t.score} {number(linked,'score_min')} · {t.rank} {number(linked,'rank_min')}</> :
                <>{t.unmatched}　{hidden}</>}</p>
              {change2025 && <p>{(change2025[9] === 'g' ? t.trendGroup : t.trendDetail)}　2025 {t.score} {change2025[5]} · {t.rank} {change2025[6] ?? '—'} → 2026 {t.score} {change2025[7]} · {t.rank} {change2025[8] ?? '—'}（{diff > 0 ? '+' : ''}{diff}）</p>}
            </td></tr>}
          </tbody>;
        })}
      </table>}
    {pages > 1 && <nav className="g-pages" aria-label={title}>
      <button disabled={page === 1} onClick={() => go(page-1)}>{t.previous}</button>
      <label><span className="sr-only">{t.page}</span>
        <input type="number" min="1" max={pages} defaultValue={page} key={page}
          onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur(); }}
          onBlur={e => { if (e.target.value && e.target.validity.valid) go(Number(e.target.value)); else e.target.value = String(page); }}/>
        / {format(pages)}
      </label>
      <button disabled={page === pages} onClick={() => go(page+1)}>{t.next}</button>
    </nav>}
  </section>;
}
