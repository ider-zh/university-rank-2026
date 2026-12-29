import { useEffect, useState } from 'react';
import SiteProvider, { useSite, Loading, Retry } from './Site';
import Rankings from './Rankings';
import { localizedName } from '../lib/locale-routing.mjs';
import { asset, read, validUniversity, type Site } from '../lib/site';
import type { CatalogUniversity, Featured, UniversityMedia } from '../lib/catalog-types';
import type { Language } from '../lib/gaokao-copy';

type Ranking = {release:string; universities:CatalogUniversity[]; logos:Record<string,string>; featured:Featured[]};

async function loadRanking(site: Site, signal: AbortSignal) {
  const data = await read<Ranking>(site, 'rankings', signal);
  if (data.release !== site.release || !Array.isArray(data.universities) ||
      data.universities.length !== site.universityCount || !data.universities.every(validUniversity) ||
      new Set(data.universities.map(u => u.id)).size !== site.universityCount ||
      !Array.isArray(data.featured)) throw Error('Invalid ranking');
  const logos = Object.fromEntries(Object.entries(data.logos).map(([id, path]) => [id, asset(site, path)]));
  for (const f of data.featured) if (f.logo && !logos[f.id]) logos[f.id] = asset(site, f.logo.url);
  return { ...data, logos, site };
}

function Cover({site, locale, university}: {site:Site; locale:Language; university:CatalogUniversity}) {
  const [cover, setCover] = useState<UniversityMedia['hero']>(null);
  useEffect(() => {
    const controller = new AbortController();
    read<UniversityMedia & {id:string; release:string}>(site, 'universities/' + university.id + '/media', controller.signal)
      .then(({id, release, hero}) => {
        if (id === university.id && release === site.release && hero &&
          site.display[id]?.[hero.sha256 ?? ''] !== 'omit') setCover({...hero, url:asset(site, hero.url)});
      }).catch(() => {});
    return () => controller.abort();
  }, [site, university]);
  if (!cover) return null;
  const href = '/' + locale + '/university/' + university.id + '/';
  const name = localizedName(university.names, locale);
  const country = university.countryCode && new Intl.DisplayNames([locale], {type:'region'}).of(university.countryCode);
  return <figure className="cover-story">
    <a href={href}><img src={cover.url} width={cover.width} height={cover.height} alt={name} fetchPriority="high" onError={() => setCover(null)} /></a>
    <figcaption><span><span className="eyebrow">{locale === 'zh' ? '校园一瞥' : locale === 'ja' ? 'キャンパスの風景' : 'CAMPUS VIEW'}</span>
      <a href={href}>{[name,country].filter(Boolean).join(' · ')} ↗</a></span></figcaption>
  </figure>;
}

function Intro({locale, children}:{locale:Language;children?:React.ReactNode}) {
  const zh = locale === 'zh', ja = locale === 'ja';
  return (
    <section className="atlas-intro">
      <div className="intro-copy">
      <p className="eyebrow">{zh ? '高等教育 / 院校与排名' : ja ? '高等教育 / 大学とランキング' : 'HIGHER EDUCATION / UNIVERSITIES & RANKINGS'}</p>
      <h1 className="display">{zh ? '世界大学，' : ja ? '世界の大学、' : 'A world of'}<br /><span>{zh ? '各有所长。' : ja ? 'それぞれの強み。' : 'possibilities.'}</span></h1>
      <p className="intro-deck">{zh ? '从学术实力到校园生活，读懂一所大学。以你关心的维度，寻找值得深入了解的学校。' : ja ? '研究力からキャンパスライフまで、気になる大学をさまざまな視点で比べてみましょう。' : 'Understand a university, from academic strengths to campus life. Explore institutions through the dimensions that matter to you.'}</p>
      <a className="editorial-link" href="#rankings">{zh ? '探索大学排名' : ja ? '大学ランキングを見る' : 'Explore the rankings'} <span aria-hidden="true">↓</span></a>
      </div>
      {children}
    </section>
  );
}

function Collection({locale}: {locale:Language}) {
  const current = useSite();
  const [ranking, setRanking] = useState<Awaited<ReturnType<typeof loadRanking>>>();
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  const zh = locale === 'zh', ja = locale === 'ja';
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    loadRanking(current, controller.signal).then(next => {
      if (!controller.signal.aborted) setRanking(next);
    }).catch(() => {
      if (!controller.signal.aborted) { setFailed(true); setRanking(undefined); }
    });
    return () => controller.abort();
  }, [current, attempt]);
  useEffect(() => {
    if (ranking && location.hash === '#rankings') document.getElementById('rankings')?.scrollIntoView();
  }, [!!ranking]);
  if (!ranking) return <>
    <Intro locale={locale} />
    {failed ? <Retry locale={locale} retry={() => retry(n => n+1)} /> : <Loading locale={locale} />}
  </>;
  const {site, universities, featured, logos} = ranking;
  const university = universities.find(u => u.id === site.coverId);
  return <>
    <Intro locale={locale}>
      {university && <Cover key={site.version} {...{university, site, locale}} />}
    </Intro>
  <div className="atlas-index" aria-label={zh ? '收录概览' : ja ? '収録内容' : 'Collection overview'}><span><strong>{site.universityCount.toLocaleString(locale)}</strong> {zh ? '所精选大学' : ja ? '大学' : 'universities'}</span><span><strong>{site.subjects.length}</strong> {zh ? '个学科榜' : ja ? '分野別ランキング' : 'subject rankings'}</span><span><strong>05</strong> {zh ? '个可调维度' : ja ? '評価指標' : 'adjustable dimensions'}</span><span className="index-note">{zh ? '发现 · 比较 · 深入了解' : ja ? '探す · 比べる · 詳しく見る' : 'DISCOVER · COMPARE · EXPLORE'}</span></div>
    <Rankings locale={locale} site={site} data={universities} featured={featured} logos={logos} />
  </>;
}

export default function Home({locale}: {locale:Language}) {
  return <SiteProvider locale={locale} intro={<Intro locale={locale} />}><Collection locale={locale} /></SiteProvider>;
}
