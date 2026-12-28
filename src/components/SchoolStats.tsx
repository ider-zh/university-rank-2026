import { BookOpen, ChartNoAxesColumn, GraduationCap, Library, UsersRound } from 'lucide-react';
import { useEffect, useState, type ReactNode } from 'react';
import { costs, examScales, groups, rates, schoolStats, teaching } from '../lib/school-stats.mjs';
import type { Language } from '../lib/gaokao-copy';

type Row = { kind: string; year: number };
type Rate = Row & { value: number; n?: number };
type Exam = Row & { kind: keyof typeof examScales; p25: number; p75: number; n?: number };
type Group = Row & { denominator: number; items: { label: Record<Language, string>; value?: number | null; count?: number | null }[] };
const labels: Record<string, string[]> = {
  admission: ['录取率','Admission rate','合格率'],
  graduation_4: ['四年毕业率','4-year graduation rate','4年以内の卒業率'],
  graduation_6: ['六年毕业率','6-year graduation rate','6年以内の卒業率'],
  graduation_8: ['八年毕业率','8-year graduation rate','8年以内の卒業率'],
  graduation_lt4_150: ['标准学制 150% 内毕业率','Graduation within 150% of normal time','標準修業年限の150%以内の卒業率'],
  graduation_lt4_200: ['标准学制 200% 内毕业率','Graduation within 200% of normal time','標準修業年限の200%以内の卒業率'],
  sat_erw: ['SAT 阅读与写作','SAT Reading and Writing','SAT 読解・作文'],
  sat_math: ['SAT 数学','SAT Math','SAT 数学'],
  sat_total: ['SAT 总分','SAT total','SAT 合計'],
  act_composite: ['ACT 综合分','ACT composite','ACT 総合'],
  students: ['学生构成','Student composition','学生構成'],
  majors: ['专业分布','Degrees by major','専攻別の学位授与'],
  annual_cost: ['平均年度就学费用','Average annual cost of attendance','年間平均就学費用'],
  net_price: ['平均净价','Average net price','平均実質負担額'],
  tuition_in: ['州内学杂费','In-state tuition and fees','州内の授業料・諸費用'],
  tuition_out: ['州外学杂费','Out-of-state tuition and fees','州外の授業料・諸費用'],
  room_board: ['校内食宿费','On-campus room and board','学内の寮費・食費'],
  student_faculty: ['学生与教学人员比','Student-to-faculty ratio','学生・教員比率'],
};
const fourYearRetention = ['retention_ft4','retention_pt4'];
const scopes: Record<string, string[]> = {
  annual_cost: ['首次全日制本科生','First-time, full-time undergraduates','初入学の全日制学部生'],
  net_price: ['获联邦资助（Title IV）的首次全日制本科生','First-time, full-time undergraduates receiving Title IV aid','連邦支援（Title IV）を受ける初入学の全日制学部生'],
  tuition_in: ['州内本科生','In-state undergraduates','州内の学部生'],
  tuition_out: ['州外本科生','Out-of-state undergraduates','州外の学部生'],
  room_board: ['校内住宿本科生','Undergraduates living on campus','学内寮に住む学部生'],
  student_faculty: ['本科教学 · 学生与教学人员均按全日制当量计','Undergraduate instruction · full-time equivalents for both students and instructional staff','学部教育 · 学生と教育担当者をともにフルタイム換算'],
};

export default function SchoolStats({ id, locale }: { id: string; locale: Language }) {
  const [rows, setRows] = useState<Row[]>([]);
  useEffect(() => {
    let current = true;
    schoolStats(id).then(values => { if (current) setRows(values); });
    return () => { current = false; };
  }, [id]);
  if (!rows.length) return null;
  const index = { zh: 0, en: 1, ja: 2 }[locale];
  const t = (zh: string, en: string, ja: string) => [zh,en,ja][index];
  const number = (n: number) => n.toLocaleString(locale,{ maximumFractionDigits: 4 });
  const count = (n: number) => t(number(n)+' 人', number(n)+' students', number(n)+' 人');
  const year = (n: number) => t(n+' 年',String(n),n+'年');
  const term = (n: number) => n+'–'+(n+1)+t(' 学年','','年度');
  const entering = (n: number) => t(n+' 年入学','Entered '+n,n+'年入学');
  const sample = (n?: number) => n ? ' · ' + count(n) : '';
  const select = (kinds: string[]) => rows.filter(row => kinds.includes(row.kind));
  const circles = select(rates) as Rate[];
  const exams = select(Object.keys(examScales)) as Exam[];
  const distributions = select(groups) as Group[];
  const money = select(costs) as Rate[];
  const tuition = money.filter(row => row.kind !== 'annual_cost' && row.kind !== 'net_price');
  const principal = money.filter(row => !tuition.includes(row));
  const sameExamScope = exams.every(item => item.year === exams[0].year && item.n === exams[0].n);
  const examScope = ({year:y, n}: Exam) => <p>{entering(y)} · {t('首次攻读学位或证书且提交该成绩者','First-time degree or certificate students submitting this score','学位・修了証課程の初入学者のうち成績提出者')}{sample(n)}</p>;
  const education = select(teaching) as Rate[];
  const part = (key: string, title: string, icon: ReactNode, children: ReactNode) => (
    <section id={key} className="school-stats border-t border-line py-9" data-school-section={title} aria-labelledby={key+'-title'}>
      <h2 id={key+'-title'} className="mb-5 text-lg font-semibold">{icon}{title}</h2>
      <div className="stat-pair">{children}</div>
    </section>
  );
  function ratesView({ kind, value, year: y, n }: Rate) {
    const applicant = kind === 'admission';
    const short = kind.startsWith('graduation_lt4');
    const population = applicant
      ? t('首次申请学位或证书者','First-time degree or certificate applicants','学位・修了証課程への初回志願者')
      : t('首次全日制学位或证书生（调整后）','Adjusted first-time, full-time degree or certificate cohort','初入学の全日制学位・修了証課程生（調整後）');
    return <div className="stat-rate" key={kind}>
      <div className="stat-ring" style={{ backgroundImage: 'conic-gradient(var(--tone) '+value+'%, var(--track) 0)' }}>
        <strong>{number(value)}%</strong>
      </div>
      <h4>{labels[kind][index]}</h4>
      <p>{applicant ? year(y) : entering(y)}{sample(n)}</p>
      <p>{!applicant && (short ? t('不足四年制','Under 4 years','4年制未満') : t('四年制','4-year','4年制')) + ' · '}{population}</p>
    </div>;
  }
  function range(item: Exam) {
    const { kind, p25, p75 } = item;
    const [low,high] = examScales[kind];
    const position = (points: number) => 100 * (points - low) / (high - low);
    return <div key={kind} className="stat-exam">
      <div className="stat-line"><h4>{labels[kind][index]}</h4><strong>{p25} – {p75}</strong></div>
      <div className="stat-track" aria-hidden="true">
        <i style={{ left: position(p25)+'%', width: (position(p75)-position(p25))+'%' }} />
      </div>
      <div className="stat-line stat-scale"><span>{low}</span><span>{high}</span></div>
      {!sameExamScope && examScope(item)}
    </div>;
  }
  function bars({ kind, year: y, denominator, items }: Group) {
    const people = kind === 'students';
    const Icon = people ? UsersRound : Library;
    return <div className="stat-pane" key={kind}>
      <h3><Icon className="school-icon" aria-hidden="true" />{labels[kind][index]}</h3>
      <p>{people ? year(y)+' · '+t('在读本科生 ','Enrolled undergraduates · ','在籍学部生 ')+count(denominator)
        : term(y)+' · '+t('学士学位第一专业授予 ','Bachelor’s degrees by first major · ','学士号授与（第一専攻）')+number(denominator)+t(' 次','',' 件')}</p>
      <div className="stat-line stat-scale" aria-hidden="true"><span>0%</span><span>100%</span></div>
      <dl>{items.map(({label,value: supplied,count: amount}) => {
        const value = amount != null ? amount / denominator * 100 : supplied ?? null;
        const percent = value === null ? t('未披露','Not disclosed','非公表')
          : value > 0 && value < .0001 ? '<0.0001%' : value < 100 && value > 99.9999 ? '>99.9999%' : number(value)+'%';
        return <div className="stat-line" key={label[locale]}>
          <dt>{label[locale]}</dt>
          <dd>{amount != null && <small>{number(amount)} · </small>}{percent}</dd>
          {value !== null && <dd className="stat-track" aria-hidden="true"><i style={{width: value+'%'}} /></dd>}
        </div>;
      })}</dl>
    </div>;
  }
  function fact({ kind, value, year: y }: Rate) {
    const retention = kind.startsWith('retention');
    const four = fourYearRetention.includes(kind);
    const full = kind.startsWith('retention_ft');
    const population = full ? t('全日制','Full-time','全日制') : t('非全日制','Part-time','パートタイム');
    const cohort = four ? t('四年制院校首次攻读学士或同等学位者','first-time bachelor’s or equivalent students at 4-year institutions','4年制の初入学者（学士または同等の学位課程）')
      : t('不足四年制院校首次攻读学位或证书者','first-time degree or certificate students at institutions under 4 years','4年制未満の初入学者（学位・修了証課程）');
    return <div className="stat-fact" key={kind}>
      <dt>{retention ? population+' · '+t('次年留存率','Second-year retention','翌年の在籍継続率') : labels[kind][index]}</dt>
      <dd>{retention ? number(value)+'%' : kind === 'student_faculty' ? number(value)+' ∶ 1' : 'USD '+number(value)}</dd>
      <dd>{term(y)} · {retention ? cohort : scopes[kind][index]}</dd>
    </div>;
  }
  return <>
    {(circles.length > 0 || exams.length > 0) && part('admissions', t('录取、毕业与入学成绩','Admissions, graduation and scores','入学・卒業と試験成績'), <GraduationCap className="school-icon" aria-hidden="true" />, <>
      {!!circles.length && <div className="stat-pane"><h3>{t('录取与毕业','Admission and graduation','合格率と卒業率')}</h3>
        <div className="stat-rates">{circles.map(ratesView)}</div></div>}
      {!!exams.length && <div className="stat-pane"><h3>{t('入学成绩 · 第 25 至 75 百分位','Scores · 25th to 75th percentile','入学時成績 · 第25～75パーセンタイル')}</h3>
        {sameExamScope && examScope(exams[0])}{exams.map(range)}</div>}
    </>)}
    {!!distributions.length && part('distributions',t('学生与专业分布','Students and majors','学生と専攻の分布'), <ChartNoAxesColumn className="school-icon" aria-hidden="true" />, distributions.map(bars))}
    {(money.length > 0 || education.length > 0) && part('costs',t('费用与教学','Costs and instruction','学費と教育'), <BookOpen className="school-icon" aria-hidden="true" />, <>
      {!!money.length && <div className="stat-pane"><h3>{t('年度就学费用','Annual costs','年間就学費用')}</h3>
        {!!principal.length && <dl className="stat-prices">{principal.map(fact)}</dl>}
        {!!tuition.length && <dl>{tuition.map(fact)}</dl>}
      </div>}
      {!!education.length && <div className="stat-pane"><h3>{t('教学与学习','Learning and teaching','教育と学習')}</h3><dl>{education.map(fact)}</dl>
        {education.some(r => fourYearRetention.includes(r.kind)) && <p>{t('四年制留存率按调整后的入学人群统计，计入次年秋仍在本校就读或已在本校取得学士或同等学位者。','At four-year institutions, retention includes students in the adjusted cohort still enrolled the next fall or already awarded a bachelor’s or equivalent degree at the same institution.','4年制の継続率は調整後の入学者のうち、翌秋も同校に在籍するか、同校で学士または同等の学位を取得した人の割合です。')}</p>}
      </div>}
    </>)}
  </>;
}
