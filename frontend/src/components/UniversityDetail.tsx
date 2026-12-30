import { bindAlumni } from "../scripts/alumni";
import { useEffect, useRef, useState } from "react";
import Infobox from "./Infobox";
import SchoolHeader, { type Introduction } from "./SchoolHeader";
import type { Overview } from './SchoolOverview';
import SchoolNews from './SchoolNews';
import { SchoolVideos, useAccounts } from './SchoolMedia';
import SchoolGallery from './SchoolGallery';
import UsSupplement from './UsSupplement';
import Gaokao from './Gaokao';
import SchoolProfileView from './SchoolProfile';
import { profileDisplayName, profileApiUrl, validateRuntimeProfile } from '../lib/school-profile.mjs';
import type { SchoolProfile } from '../lib/school-profile-types';
import { type School, admissionSchools, profilePath } from '../lib/gaokao-schools';
import { gaokaoAllowed } from '../lib/gaokao-gate.mjs';
import { browserProfileApiBase } from '../lib/runtime-config.mjs';
import { type Language } from '../lib/gaokao-copy';
import {
  METRICS,
  metricLabels,
  type CatalogDetail,
  type Locale,
  type UniversityMedia,
} from "../lib/catalog-types";

import SiteProvider, { Loading, Retry, useSite } from './Site';
import { api, asset, getJSON, optional, prefix, qid, read, validUniversity, type Site } from '../lib/site';
import { score, ui } from '../lib/i18n.mjs';

type Props = { locale:Language };
export default function UniversityDetail({locale}:Props) {
  return <SiteProvider locale={locale}><Route locale={locale} /></SiteProvider>;
}

function Route({locale}:Props) {
  const site = useSite();
  const route = () => {
    const query = new URLSearchParams(location.search);
    const id = location.pathname.match(/\/university\/(Q[1-9]\d*)\/?$/)?.[1] || query.get('id') || '';
    return {id, code:id ? '' : query.get('school') || ''};
  };
  const [{id, code}, setRoute] = useState(route);
  useEffect(() => {
    const readRoute = () => setRoute(route());
    window.addEventListener('popstate', readRoute);
    return () => window.removeEventListener('popstate', readRoute);
  }, []);
  const key = [site.version, locale, id, code].join(':');
  if (/^[1-9]\d*$/.test(code)) return <AdmissionProfile key={key} code={code} locale={locale} />;
  return qid.test(id) ? <CatalogProfile key={key} id={id} locale={locale} /> : <Choose locale={locale} />;
}

function Choose({locale}:Props) {
  return <p role="status" className="py-10"><a href={'/'+locale+'/#rankings'}>{ui(locale,'choose')}</a></p>;
}

function AdmissionProfile({ code, locale }: Props & {code:string}) {
  const site = useSite();
  const [title,setTitle] = useState<string | null>();
  const [failed,setFailed] = useState(false);
  const [attempt,retry] = useState(0);
  useEffect(() => {
    const query = new URLSearchParams(location.search);
    if (locale !== 'zh') {
      location.replace(profilePath('zh', code, query));
      return;
    }
    const controller = new AbortController();
    const {signal} = controller;
    read<School[]>(site, 'admissions/links', signal).then(async links => {
      if (signal.aborted) return;
      const pair = links.find(s => String(s.school_id) === code);
      if (pair?.qid && qid.test(pair.qid)) {
        location.replace(profilePath(locale, code, query, pair.qid));
        return;
      }
      const schools = await admissionSchools(site, signal);
      if (signal.aborted) return;
      if (schools[code]) document.title = schools[code] + ' · UniRank';
      setTitle(schools[code] || null);
    }).catch(() => { if (!signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [site, code, locale, attempt]);
  if (failed) return <Retry locale={locale} retry={() => {setFailed(false);retry(i=>i+1);}} />;
  if (title === null) return <Choose locale={locale} />;
  if (!title) return <Loading locale={locale} />;
  return <>
    <header className="my-8 border-b-4 border-accent bg-ink p-8 text-white">
      <p className="mb-4 text-sm">{ui(locale, "profile")}</p>
      <h1 className="display text-4xl" lang="zh">{title}</h1>
    </header>
    <Gaokao school={{school_id:Number(code),title}} locale={locale} />
  </>;
}

function Alumni({ id, language }: {id:string; language:Language}) {
  const site = useSite();
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (ref.current) return bindAlumni(ref.current, site, id);
  }, [id, site]);
  return <section className="border-t border-line py-9">
    <details ref={ref} open data-alumni
      data-locale={language}>
      <summary className="cursor-pointer py-2 text-lg font-semibold">{ui(language,'alumni')}</summary>
      <div data-status role="status" aria-live="polite" className="py-6 text-sm text-muted" />
      <button data-retry type="button" hidden className="mb-6 rounded border border-line px-4 py-2 text-sm">{ui(language,'retry')}</button>
      <div data-people className="alumni-grid mt-4" />
    </details>
  </section>;
}

async function loadDetail(site:Site, id:string, signal:AbortSignal) {
  const path = 'universities/' + id;
  const detail = await read<CatalogDetail>(site, path, signal);
  if (detail.release !== site.release || detail.university?.id !== id || !validUniversity(detail.university) ||
      !['en','zh'].every(key => {
        const p = detail.profiles?.[key as Locale];
        return typeof p?.name === 'string' && Array.isArray(p.infobox) && Array.isArray(p.externalRankings);
      })) throw Error('Invalid detail');
  return detail;
}

async function liveProfile(id:string, release:string, signal:AbortSignal) {
  const url = profileApiUrl(browserProfileApiBase(), id, release);
  const raw = await getJSON<SchoolProfile>(url, signal);
  const checked = validateRuntimeProfile(raw, {qid:id, release});
  if (!checked.ok) throw Error('Invalid live profile');
  return checked.profile;
}

async function loadSections(site:Site, detail:CatalogDetail, locale:Language, signal:AbortSignal) {
  const {release} = site;
  const id = detail.university.id;
  const path = 'universities/' + id;
  let failed = false;
  const section = async <T,>(name:string) => {
    try { return await optional<T>(site, path + '/' + name, signal); }
    catch { failed = true; return null; }
  };
  const [raw, images, text, links] = await Promise.all([
    section<SchoolProfile>('profile'),
    section<UniversityMedia & {id:string;release:string}>('media'),
    section<Overview>('overview'),
    gaokaoAllowed({locale,countryCode:detail.university.countryCode})
      ? read<School[]>(site, 'admissions/links', signal).catch(() => {failed = true; return [];}) : [],
  ]);
  const validated = raw && validateRuntimeProfile(raw, {qid:id, release});
  const schoolProfile = validated?.ok ? validated.profile : null;
  const overview = text?.id === id && text.release === release && text.paragraphs ? text : null;
  let introduction: Introduction | null = null;
  if (!schoolProfile && !overview) {
    const fallback = await section<Introduction>('content');
    if (fallback?.id === id && fallback.release === release) introduction = fallback;
  }
  let media:UniversityMedia | null = null;
  if (images?.id === id && images.release === release) {
    const resolve = (img:UniversityMedia['hero']) => img && {...img,url:asset(site,img.url)};
    media = {logo:resolve(images.logo),hero:resolve(images.hero)};
  }
  return {schoolProfile, overview, introduction, media, school:links.find(s => s.qid === id),
    failed, status:schoolProfile ? 'ok' : raw ? 'invalid' : 'missing'};
}

function CatalogProfile({ id, locale:language }: Props & {id:string}) {
  const owners = useAccounts(id);
  const site = useSite();
  const { release } = site;
  const zh = language === 'zh';
  const [data,setData] = useState<CatalogDetail>();
  const [page,setPage] = useState<Awaited<ReturnType<typeof loadSections>>>();
  const [live,setLive] = useState<SchoolProfile | null>(null);
  const [withdrawn,setWithdrawn] = useState(false);
  const hadLive = useRef(false);
  const [error,setError] = useState('');
  const [attempt,retry] = useState(0);
  const reload = () => { setError(''); retry(n => n+1); };
  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    document.documentElement.dataset.profileLoad = 'loading';
    let pending = false;
    async function refresh() {
      if (pending || signal.aborted) return;
      pending = true;
      try {
        const profile = await liveProfile(id,release,signal);
        if (!signal.aborted) {
          hadLive.current = true;
          setWithdrawn(false);
          setLive(profile);
        }
      } catch (e) {
        if (!signal.aborted && e instanceof Error && ['404','410'].includes(e.message)) {
          setWithdrawn(hadLive.current || e.message === '410');
          setLive(null);
        }
      } finally { pending = false; }
    }
    loadDetail(site, id, signal).then(async detail => {
      if (signal.aborted) return;
      setData(detail);
      void refresh();
      window.addEventListener('unirank:refresh', refresh, {signal});
      const sections = await loadSections(site,detail,language,signal);
      if (!signal.aborted) setPage(sections);
    }).catch(e => { if (!signal.aborted) setError(e.message); });
    return () => controller.abort();
  }, [site, id, language, release, attempt]);
  const schoolProfile = withdrawn ? null : live ?? page?.schoolProfile ?? null;
  const shown = data?.profiles[language] ?? data?.profiles.en;
  const heroName = data && shown && (data.university.names[language] ||
    (schoolProfile ? profileDisplayName(schoolProfile, language, '', data.university.names.en) : '') ||
    shown.name);
  useEffect(() => {
    if (!heroName) return;
    const previous = document.title;
    document.title = heroName + ' · UniRank';
    return () => {document.title = previous;};
  }, [heroName]);
  useEffect(() => {
    document.documentElement.dataset.profileLoad = withdrawn ? 'missing' : live ? 'ok' : page?.status ?? 'loading';
  }, [withdrawn,live,page]);
  if (error === '404') return <Choose locale={language} />;
  if (error) return <Retry locale={language} retry={reload} />;
  if (!data || !shown || !heroName) return <Loading locale={language} />;
  const {overview, media, school, introduction} = page ?? {};
  const u = data.university;
  const nameLanguage = u.names[language] || (heroName !== u.names.en &&
    heroName !== data.profiles.en.name && heroName !== profileDisplayName(schoolProfile,'en','',u.names.en))
    ? language : 'en';
  const country = u.countryCode
    ? new Intl.DisplayNames([language], { type: "region" }).of(u.countryCode)
    : "";

  return (
    <>
      <SchoolHeader name={heroName} nameLanguage={nameLanguage} id={u.id} englishName={u.names.en} country={country || ""}
        locale={language}
        website={shown.website} media={media} owners={owners} />
      <SchoolProfileView profile={schoolProfile} locale={language}
        catalog={shown} qid={id} overview={withdrawn ? null : overview} introduction={withdrawn ? null : introduction ?? null} />
      {page?.failed && <Retry locale={language} retry={reload} />}
      {school && gaokaoAllowed({ locale: language, countryCode: u.countryCode }) && (
        <Gaokao
          school={school}
          locale={language}
          countryCode={u.countryCode ?? ''}
          profileApiBase={browserProfileApiBase()}
        />
      )}
      {['US','PR','GU','VI','AS','MP'].includes(u.countryCode||'')&&<UsSupplement id={u.id} release={release} locale={language} />}
      <Infobox profile={shown} locale={language} mode="rankings-only" />
      <SchoolGallery id={u.id} locale={language} release={release} />
      <SchoolNews id={u.id} locale={language} apiBase={import.meta.env.PUBLIC_NEWS_API_BASE ?? api} imageBase={prefix(site)} />
      <SchoolVideos id={u.id} locale={language} owners={owners} />
      <section className="border-t border-line py-9">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">
            {zh ? "五维表现" : language === 'ja' ? "五つの指標" : "Academic profile"}
          </h2>
          <p className="text-xs text-muted">
            {ui(language,'rank')} {u.siteRank ?? u.sourceRank} ·{" "}
            {ui(language,'score')} {score(u.sourceScore * 100, language)}
          </p>
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          {METRICS.map((key) => (
            <div
              key={key}
              className="rounded-lg border border-line bg-white/60 p-5"
            >
              <p className="text-xs text-muted">{metricLabels[language][key]}</p>
              <p className="display mt-3 text-3xl">
                {score(u.metrics[key] * 100, language)}
              </p>
            </div>
          ))}
        </div>
      </section>
      {site.alumniIds.includes(id) && <Alumni id={id} language={language} />}
    </>
  );
}
