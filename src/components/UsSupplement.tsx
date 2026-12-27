import { Landmark } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { Language } from '../lib/gaokao-copy';
import { categories, disclosed, geographies, reportingYear, reportItem, type Metric, type Safety } from '../lib/campus-reports';
import SchoolStats from './SchoolStats';

type Props = { id: string; release: string; locale: Language };
type Institution = { unitid: string; name: string; outcomes: Record<string,Metric>; safety: Safety[] };
const text = (locale: Language) => (zh: string, en: string, ja: string) => locale === 'zh' ? zh : locale === 'en' ? en : ja;
const outcomeTitles = {
  median6: ['入学后第 6 年收入中位数','Median earnings 6 years after entry','入学6年後の収入中央値'],
  median10: ['入学后第 10 年收入中位数','Median earnings 10 years after entry','入学10年後の収入中央値'],
  debt: ['毕业生联邦贷款债务中位数','Median federal loan debt at graduation','卒業時の連邦学生ローン債務中央値'],
  repayment3: ['进入还款 3 年后的还款率','3-year repayment rate','返済開始3年後の返済率'],
};

function outcomesOf(institution: Institution) {
  return (Object.keys(outcomeTitles) as (keyof typeof outcomeTitles)[]).flatMap(key => {
    const metric = institution.outcomes?.[key];
    const rate = key === 'repayment3';
    if (!metric || !disclosed(metric) || metric.value === null || metric.unit !== (rate ? 'percent' : 'usd')
      || (rate && metric.value > 100)) return [];
    return [{ key, rate, value: metric.value, year: reportingYear(metric) }];
  });
}

function Outcomes({ rows, locale }: { rows: ReturnType<typeof outcomesOf>; locale: Language }) {
  const t = text(locale);
  const definition = t('指标定义', 'Definition', '指標の定義');
  const earningsDefinition = (years: number) => t(
    '将入学后第 ' + years + ' 年的年收入从低到高排列，取中间值。',
    'The midpoint of annual earnings ' + years + ' years after entry.',
    '入学' + years + '年後の年収を低い順に並べたときの中央値です。'
  );
  const definitions = {
    median6: earningsDefinition(6),
    median10: earningsDefinition(10),
    debt: t('将毕业时的联邦学生贷款债务金额从低到高排列，取中间值。','The midpoint of federal student loan debt at graduation.','卒業時の連邦学生ローン債務額の中央値です。'),
    repayment3: t('进入还款期后 3 年内至少偿还 1 美元本金的借款人比例。','The share of borrowers who paid down at least USD 1 of principal within 3 years of entering repayment.','返済開始から3年以内に元金を1米ドル以上返済した借り手の割合です。'),
  };
  const index = { zh: 0, en: 1, ja: 2 }[locale];
  const earnings = t('接受联邦资助、已工作且不再在读的往届学生','Federally aided former students working and not enrolled','連邦支援を受け、現在は就業し在学していない元学生');
  const debt = t('毕业时有联邦学生贷款的借款人','Graduates who borrowed federal student loans','連邦学生ローンを利用した卒業生');
  const borrowers = t('进入还款期的联邦学生贷款借款人','Federal student loan borrowers entering repayment','返済期間に入った連邦学生ローンの借り手');
  const has = (kind: string) => rows.some(r => r.key.startsWith(kind));
  const title = [has('median') && t('收入','Earnings','収入'), has('debt') && t('债务','Debt','債務'), has('repayment') && t('还款','Repayment','返済')].filter(Boolean).join(' · ');
  return <>
    <h3 className="mb-4 mt-7 font-semibold">{title}</h3>
    <dl className="outcome-grid">
      {rows.map(({ key, rate, value, year }) => <div key={key}>
        <dt>{outcomeTitles[key][index]}</dt>
        <dd className="display outcome-value">
          {!rate && <small>USD </small>}{value.toLocaleString(locale, { maximumFractionDigits: 4 })}{rate && '%'}
        </dd>
        <dd className="outcome-scope">{year && <span>{t('报告年 ','Reporting year ','報告年 ')}{year} · </span>}{rate ? borrowers : key === 'debt' ? debt : earnings}</dd>
        <dd>
          <details className="outcome-defs">
            <summary>{definition}<span className="sr-only"> · {outcomeTitles[key][index]}</span></summary>
            <p>{definitions[key]}</p>
          </details>
        </dd>
      </div>)}
    </dl>
  </>;
}

function CampusReports({ safety, locale }: { safety: Safety[]; locale: Language }) {
  const t = text(locale);
  const i = {zh:0, en:1, ja:2}[locale];
  const [campus,setCampus] = useState('');
  const [year,setYear] = useState('');
  const [place,setPlace] = useState('campus');
  const [category,setCategory] = useState('Criminal_Offenses');
  const campusOptions = [...new Map(safety.map(r => [r.campusId,r.campusName]))]
    .sort(([a],[b]) => a.localeCompare(b,undefined,{numeric:true}));
  const selectedCampus = campus || campusOptions[0][0];
  const campusRows = safety.filter(r => r.campusId === selectedCampus);
  const years = [...new Set(campusRows.map(r => r.year))].sort((a,b) => b-a);
  const selectedYear = year ? Number(year) : years[0];
  const rows = campusRows.filter(r => r.year === selectedYear && r.geography === place && r.category === category);
  const heading = t('校园安全报告','Campus safety reports','キャンパス安全報告');
  const unknown = t('未披露','Not disclosed','非公表');
  const conflict = t('数值冲突','Conflicting counts','報告数の不一致');
  const fires = category === 'Fires';
  const caption = [campusOptions.find(([key]) => selectedCampus === key)?.[1], selectedYear,
    geographies[place as keyof typeof geographies][i], categories[category as keyof typeof categories][i]].join(' · ');
  const counts = rows.flatMap(row => row.metrics.map(m => ({
    name: row.facility || reportItem(m.key,locale),
    value: row.conflict || m.status === 'conflict' ? conflict
      : disclosed(m) && Number.isSafeInteger(m.value) ? m.value!.toLocaleString(locale) : unknown,
  })));
  return <details data-campus-safety className="campus-reports group">
    <summary>{heading}
      <span className="group-open:hidden">{t('展开查看','View report','開く')}</span>
      <span className="hidden group-open:inline">{t('收起','Collapse','閉じる')}</span>
    </summary>
    <div className="report-filters">
      <label>{t('校区','Campus','キャンパス')}
        <select value={selectedCampus} onChange={e => { setCampus(e.target.value); setYear(''); }}>
          {campusOptions.map(([key,name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </label>
      <label>{t('报告年份','Report year','報告年')}
        <select value={selectedYear} onChange={e => setYear(e.target.value)}>
          {years.map(y => <option key={y}>{y}</option>)}
        </select>
      </label>
      <label>{t('地点','Location','場所')}
        <select value={place} onChange={e => { setPlace(e.target.value); if (fires && e.target.value !== 'housing') setCategory('Criminal_Offenses'); }}>
          {Object.entries(geographies).map(([key,label]) => <option value={key} key={key}>{label[i]}</option>)}
        </select>
      </label>
      <label>{t('报告类别','Category','報告区分')}
        <select value={category} onChange={e => { setCategory(e.target.value); if (e.target.value === 'Fires') setPlace('housing'); }}>
          {Object.entries(categories).map(([key,label]) => <option value={key} key={key}>{label[i]}</option>)}
        </select>
      </label>
    </div>
    <p role="status" className="report-scope">{caption}{!counts.length && ' · '+unknown}</p>
    {!!counts.length && <div key={caption} className="report-scroll" role="region" aria-label={heading} tabIndex={0}>
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead><tr>
          <th scope="col">{fires ? t('宿舍','Residence','学生寮') : t('报告项目','Reported incident','報告項目')}</th>
          <th scope="col">{t('报告数（件）','Reports','報告数（件）')}</th>
        </tr></thead>
        <tbody>{counts.map(({name,value}, j) => <tr key={j}>
          <th scope="row">{name}</th><td>{value}</td>
        </tr>)}</tbody>
      </table>
    </div>}
  </details>;
}

function ExistingReports({ id, release, locale }: Props) {
  const t = text(locale);
  const [data,setData] = useState<Institution[] | null>(null);
  const [failed,setFailed] = useState(false);
  const [attempt,setAttempt] = useState(0);
  const [unit,setUnit] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/us-data/'+release+'/'+id+'.json',{signal: controller.signal}).then(async r => {
      if (!r.ok) throw Error();
      const value = await r.json();
      if (value.id !== id || value.release !== release || !Array.isArray(value.institutions)) throw Error();
      const visible = value.institutions.filter((item: Institution) => outcomesOf(item).length || item.safety?.length);
      if (!controller.signal.aborted) setData(visible);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  },[id,release,attempt]);
  if (failed) return <button className="my-6 underline" onClick={() => { setFailed(false); setAttempt(a => a+1); }}>
    {t('重新加载学校统计','Reload school statistics','大学の統計を再読み込み')}
  </button>;
  if (!data) return <p role="status" className="sr-only">{t('正在加载学校统计','Loading school statistics','大学の統計を読み込んでいます')}</p>;
  const institution = data.find(i => i.unitid === unit) ?? data[0];
  if (!institution) return null;
  const rows = outcomesOf(institution);
  const heading = t('学生发展与校园记录','Student outcomes and campus reports','学生の状況とキャンパスの報告');
  return <section id="us-data" data-school-section={heading} className="border-t border-line py-9" aria-labelledby="us-title">
    <h2 id="us-title" className="text-lg font-semibold"><Landmark className="school-icon" aria-hidden="true" />{heading}</h2>
    {data.length > 1 && <label className="report-institution">{t('统计机构','Institution','教育機関')}
      <select value={institution.unitid} onChange={e => setUnit(e.target.value)}>
        {data.map(item => <option key={item.unitid} value={item.unitid}>{item.name}</option>)}
      </select>
    </label>}
    {!!rows.length && <Outcomes rows={rows} locale={locale} />}
    {!!institution.safety?.length && <CampusReports key={institution.unitid} safety={institution.safety} locale={locale} />}
  </section>;
}

export default function UsSupplement(props: Props) {
  return <>
    <SchoolStats key={props.id} id={props.id} locale={props.locale} />
    <ExistingReports key={props.release + '/' + props.id} {...props} />
  </>;
}
