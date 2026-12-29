import { useEffect,useRef,useState } from 'react';
import type { Language } from '../lib/gaokao-copy';
import { optional } from '../lib/site';
import { ui } from '../lib/i18n.mjs';
import { useSite, Loading, Retry } from './Site';
type Metric={value:number|null;unit:string;reportingYear:string|null};
type Safety={year:number;campusId:string;campusName:string;category:string;geography:string;facility?:string;conflict?:boolean;metrics:{key:string;value:number|null}[]};
type Institution={name:string;outcomes:Record<string,Metric>;safety:Safety[]};
type Data={id:string;release:string;institutions:Institution[]};
const labels:Record<string,string>={
  'Murder/Non-negligent manslaughter':'谋杀／非过失杀人','Negligent manslaughter':'过失杀人','Rape':'强奸','Fondling':'猥亵','Incest':'乱伦','Statutory rape':'法定强奸',
  'Robbery':'抢劫','Aggravated assault':'严重袭击','Burglary':'入室盗窃','Motor vehicle theft':'机动车盗窃','Arson':'纵火',
  'Domestic violence':'家庭暴力','Dating violence':'约会暴力','Stalking':'跟踪骚扰','Illegal weapons possession':'非法持有武器','Drug law violations':'毒品法规违规','Liquor law violations':'酒类法规违规',
  'Simple assault':'普通袭击','Larceny-theft':'盗窃','Intimidation':'恐吓','Destruction/damage/ vandalism of property':'破坏财产','Total Fires':'报告火灾数',
};
const categories:Record<string,string>={Criminal_Offenses:'刑事案件',VAWA_Offenses:'暴力与骚扰（VAWA）',Disciplinary_Actions:'纪律处分',Hate_Crimes:'仇恨犯罪',Fires:'宿舍火灾'};
const geographies:Record<string,string>={campus:'校内',housing:'学生宿舍（校内子集）',noncampus:'校外学校物业',public:'公共区域'};
const categoriesJa:Record<string,string>={Criminal_Offenses:'刑事事件',VAWA_Offenses:'暴力・ハラスメント（VAWA）',Disciplinary_Actions:'懲戒処分',Hate_Crimes:'ヘイトクライム',Fires:'学生寮の火災'};
const geographiesJa:Record<string,string>={campus:'学内',housing:'学生寮（学内の内数）',noncampus:'学外の大学施設',public:'公共エリア'};
export default function UsSupplement({id,release,locale}:{id:string;release:string;locale:Language}){
  const site = useSite();
  const t = (key:string) => ui(locale,key);
  const zh=locale==='zh';const ja=locale==='ja';
  const section=useRef<HTMLElement>(null);
  const [visible,setVisible]=useState(false);const [data,setData]=useState<Data|null>(null);const [error,setError]=useState(false);const [attempt,setAttempt]=useState(0);
  const [unit,setUnit]=useState(0);const [campus,setCampus]=useState('');const [year,setYear]=useState('');const [geography,setGeography]=useState('campus');const [category,setCategory]=useState('Criminal_Offenses');
  useEffect(()=>{if(!section.current)return;const observer=new IntersectionObserver(([entry])=>{if(entry.isIntersecting){setVisible(true);observer.disconnect();}},{rootMargin:'250px'});observer.observe(section.current);return()=>observer.disconnect();},[]);
  useEffect(()=>{
    if(!visible)return;const controller=new AbortController();setError(false);setData(null);
    optional<Data>(site,'universities/' + id + '/us',controller.signal).then(value=>{
      if (value && (value.id !== id || value.release !== release || !Array.isArray(value.institutions))) throw Error();
      if (!controller.signal.aborted) setData(value ?? {id,release,institutions:[]});
    }).catch(()=>{if(!controller.signal.aborted)setError(true);});
    return()=>controller.abort();
  },[site,visible,id,release,attempt]);
  const institution=data?.institutions[unit]||data?.institutions[0];
  const campusOptions=[...new Map(institution?.safety.map(r=>[r.campusId,r.campusName])||[]).entries()].sort((a,b)=>a[0].localeCompare(b[0],undefined,{numeric:true}));
  const selectedCampus=campusOptions.some(([id])=>id===campus)?campus:campusOptions[0]?.[0];
  const campusRows=institution?.safety.filter(r=>r.campusId===selectedCampus)||[];
  const years=[...new Set(campusRows.map(r=>r.year))].sort((a,b)=>b-a);
  const selectedYear=years.includes(Number(year))?Number(year):years[0];
  const annual=campusRows.filter(r=>r.year===selectedYear);
  const selectedCategory=annual.some(r=>r.category===category)?category:annual[0]?.category;
  const byCategory=annual.filter(r=>r.category===selectedCategory);
  const selectedGeography=byCategory.some(r=>r.geography===geography)?geography:byCategory[0]?.geography;
  const rows=byCategory.filter(r=>r.geography===selectedGeography);
  const format = (m:Metric) => new Intl.NumberFormat(locale, m.unit === 'percent'
    ? {style:'percent', minimumFractionDigits:2, maximumFractionDigits:2}
    : {style:'currency', currency:'USD', currencyDisplay:'code', maximumFractionDigits:0})
    .format(m.unit === 'percent' ? Number(m.value)/100 : Number(m.value));
  const outcomes = Object.entries(institution?.outcomes ?? {}).filter(([,m]) => Number.isFinite(m.value));
  const selectClass='mt-2 w-full rounded border border-line bg-white px-3 py-2 text-sm';
  if (data && !institution) return null;
  return <section ref={section} className="border-t border-line py-9" aria-label={t('us')}>
    <h2 className="text-lg font-semibold">{t('us')}</h2>
    {!data&&!error&&<Loading locale={locale} />}
    {error&&<Retry locale={locale} retry={()=>setAttempt(a=>a+1)} />}
    {institution&&<>
      <p className="mt-3 text-xs leading-6 text-muted" lang="en">{institution.name}</p>
      {data && data.institutions.length>1&&<label className="mt-4 block text-sm">{t('institution')}
        <select className={selectClass} value={unit} onChange={e=>{setUnit(Number(e.target.value));setCampus('');setYear('');}}>
          {data.institutions.map((item,index)=><option value={index} key={index}>{item.name}</option>)}
        </select>
      </label>}
      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {outcomes.map(([key,m])=><div key={key} className="rounded-xl border border-line bg-white/60 p-5">
          <p className="text-xs leading-5 text-muted">{t(key)} {m.reportingYear}</p>
          <p className="mt-3 text-2xl tabular-nums">{format(m)}</p>
        </div>)}
      </div>
      {outcomes.some(([key]) => key.startsWith('median')) && <p className="mt-4 text-xs leading-6 text-muted">{t('earnings')}</p>}
      {outcomes.some(([key]) => key === 'repayment3') && <p className="mt-4 text-xs leading-6 text-muted">{t('borrowers')}</p>}
      {!!campusRows.length && <details className="group mt-9 rounded-xl border border-line p-4 sm:p-5" data-campus-safety>
      <summary className="cursor-pointer rounded font-medium focus-visible:outline-2 focus-visible:outline-offset-4">
        {zh?'校园安全报告':ja?'キャンパス安全報告':'Campus safety reports'}
        <span className="ml-3 text-xs font-normal text-muted group-open:hidden">{zh?'展开查看':ja?'表示':'View report'}</span>
        <span className="ml-3 hidden text-xs font-normal text-muted group-open:inline">{zh?'收起':ja?'閉じる':'Collapse'}</span>
      </summary>
        <div className="my-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-xs">{t('campusName')}<select className={selectClass} value={selectedCampus} onChange={e=>{setCampus(e.target.value);setYear('');}}>{campusOptions.map(([id,name])=><option key={id} value={id}>{name||institution.name}</option>)}</select></label>
          <label className="text-xs">{t('year')}<select className={selectClass} value={selectedYear} onChange={e=>setYear(e.target.value)}>{years.map(y=><option key={y}>{y}</option>)}</select></label>
          <label className="text-xs">{t('geography')}<select className={selectClass} value={selectedGeography} onChange={e=>setGeography(e.target.value)}>{Object.entries(geographies).filter(([key])=>byCategory.some(r=>r.geography===key)).map(([key,value])=><option key={key} value={key}>{zh?value:ja?geographiesJa[key]:key}</option>)}</select></label>
          <label className="text-xs">{t('category')}<select className={selectClass} value={selectedCategory} onChange={e=>{setCategory(e.target.value);if(e.target.value==='Fires')setGeography('housing');}}>{Object.entries(categories).filter(([key])=>annual.some(r=>r.category===key)).map(([key,value])=><option key={key} value={key}>{zh?value:ja?categoriesJa[key]:key.replaceAll('_',' ')}</option>)}</select></label>
        </div>
        {!!rows.length && <>
          <p className="mb-2 text-xs text-muted">{t('reports')}</p>
          <div className="max-h-[28rem] overflow-y-auto rounded-lg border border-line" tabIndex={0} role="region" aria-label={t('reports')}>
            <dl className="grid grid-cols-1 gap-px bg-line/60 sm:grid-cols-2 xl:grid-cols-3">
              {rows.flatMap((r,i)=>r.metrics.map(m=><div className="flex min-w-0 items-center justify-between gap-3 bg-white px-3 py-2.5" key={`${i}-${m.key}`}>
                <dt lang={zh && labels[m.key] ? "zh" : "en"} className="min-w-0 break-words text-xs leading-5">{r.facility|| (zh?labels[m.key]||m.key:m.key)}</dt>
                <dd className={`shrink-0 text-sm font-semibold tabular-nums ${m.value===null||m.value===0?'text-muted':'text-ink'}`}>{m.value===null?t('missing'):m.value.toLocaleString(locale)}</dd>
              </div>))}
            </dl>
          </div>
        </>}
      </details>}
    </>}
  </section>;
}
