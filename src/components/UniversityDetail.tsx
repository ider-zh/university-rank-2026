import SchoolMetrics from './SchoolMetrics';
import SchoolContents from './SchoolContents';
import AlumniBody from './AlumniBody';
import { displayRank } from '../lib/school-detail.mjs';
import { bindAlumni } from "../scripts/alumni";
import { useEffect, useRef, useState } from "react";
import Infobox from "./Infobox";
import SchoolHeader, { type Introduction } from "./SchoolHeader";
import type { Overview } from './SchoolOverview';
import SchoolNews from './SchoolNews';
import SchoolCourses from './SchoolCourses';
import SchoolGallery from './SchoolGallery';
import UsSupplement from './UsSupplement';
import SchoolDegrees from './SchoolDegrees';
import Gaokao from './Gaokao';
import SchoolProfileView from './SchoolProfile';
import { profileDisplayName, requestSchoolProfile } from '../lib/school-profile.mjs';
import type { SchoolProfile } from '../lib/school-profile-types';
import { schoolFor, schoolByCode, admissionSchools, profilePath } from '../lib/gaokao-schools';
import { gaokaoAllowed } from '../lib/gaokao-gate.mjs';
import { browserProfileApiBase } from '../lib/runtime-config.mjs';
import { labels, type Language } from '../lib/gaokao-copy';
import {
  type CatalogDetail,
  type Locale,
  type UniversityMedia,
} from "../lib/catalog-types";

const EMPTY_INTRODUCTION_IDS: string[] = [];
type ProfileState = 'loading' | 'ok' | 'missing' | 'invalid';
type Props = {
  locale: Language;
  baseUrl: string;
  release: string;
  mediaUrl: string;
  introductionIds?: string[];
  alumniIds?: string[];
  alumniBase?: string;
  socialVersions: Record<string, string>;
};

export default function UniversityDetail(props: Props) {
  const [route, setRoute] = useState<{id:string; code:string}>();
  useEffect(() => {
    const read = () => {
      const query = new URLSearchParams(location.search);
      const id = query.get('id') || '';
      const code = id ? '' : query.get('school') || '';
      if (id && ['Q13371','Q41506','Q34433','Q16952','Q16955','Q738236'].includes(id)) {
        location.replace(`/${props.locale}/university/${id}/${location.hash}`);
        return;
      }
      if (schoolByCode(code)) {
        location.replace(profilePath(props.locale, code, query));
        return;
      }
      setRoute({ id, code });
    };
    read();
    window.addEventListener('popstate', read);
    return () => window.removeEventListener('popstate', read);
  }, [props.locale]);
  if (!route) return null;
  if (route.code) return <AdmissionProfile key={route.code} code={route.code} locale={props.locale} />;
  return <CatalogProfile key={route.id} {...props} id={route.id} />;
}

const queryMessages = {
  zh: { loading: '正在加载大学资料…', missing: '请从排名列表选择一所大学。', failed: '请重试加载大学资料。' },
  en: { loading: 'Loading university details…', missing: 'Choose a university from the rankings.', failed: 'Please try loading the university details again.' },
  ja: { loading: '大学情報を読み込んでいます…', missing: 'ランキングから大学を選択してください。', failed: '大学情報をもう一度読み込んでください。' },
};

function SchoolLoading({ message }: { message: string }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), 300);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div role="status" aria-atomic="true">
      {slow && <div className="school-loading">
        <span aria-hidden="true" />
        {message}
      </div>}
    </div>
  );
}

function AdmissionProfile({ code, locale }: { code:string; locale:Language }) {
  const t = labels(locale);
  const [title,setTitle] = useState('');
  const [failed,setFailed] = useState(false);
  const [attempt,retry] = useState(0);
  useEffect(() => {
    let active = true;
    // Gaokao is Chinese-only: leave en/ja code routes before any admissions
    // request and send visitors to the Chinese version of the same school.
    if (locale !== 'zh') {
      location.replace(profilePath('zh', code, new URLSearchParams(location.search)));
      return () => { active = false; };
    }
    admissionSchools().then(schools => {
      if (!active) return;
      if (!/^[1-9]\d*$/.test(code) || !schools[code]) {
        location.replace('/zh/#rankings');
        return;
      }
      document.title = schools[code] + ' · UniRank';
      setTitle(schools[code]);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [code, locale, attempt]);
  if (failed) return <button className="block py-10 underline" onClick={() => { setFailed(false); retry(i => i+1); }}>{t.retry}</button>;
  if (!title) return <SchoolLoading message={t.loading} />;
  return <>
    <header className="my-8 border-b-4 border-accent bg-night p-8 text-white">
      <p className="mb-4 text-sm">{t.profile}</p>
      <h1 className="display text-4xl" lang="zh">{title}</h1>
    </header>
    <Gaokao school={{school_id:Number(code),title}} locale={locale} />
  </>;
}

function Alumni({ id, base, language }: {id:string; base:string; language:Language}) {
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (ref.current) return bindAlumni(ref.current);
  }, [id,base]);
  return <section id="alumni" className="border-t border-line py-9">
    <details ref={ref} className="group" open data-alumni data-school={id} data-url={`${base}/universities/${id}/alumni.json`}
      data-locale={language} data-release={base.split('/').pop()}>
      <AlumniBody locale={language} />
    </details>
  </section>;
}

function CatalogProfile({ id, socialVersions, alumniIds, alumniBase, locale:language, baseUrl, release, mediaUrl, introductionIds = EMPTY_INTRODUCTION_IDS }: Props & {id:string}) {
  const locale: Locale = language === 'ja' ? 'en' : language;
  const zh = locale === "zh";
  const [data, setData] = useState<CatalogDetail | null>(null);
  const copy = queryMessages[language];
  const validId = /^Q[1-9]\d*$/.test(id);
  const [error, setError] = useState<'failed' | 'missing'>();
  const [attempt, setAttempt] = useState(0);
  const [media, setMedia] = useState<UniversityMedia | null>(null);
  const [introduction, setIntroduction] = useState<Introduction | null>(null);
  const [overview,setOverview]=useState<Overview|null>(null);
  const [schoolProfile,setSchoolProfile]=useState<SchoolProfile|null>(null);
  const [profileState,setProfileState]=useState<ProfileState>('loading');
  useEffect(()=>{
    // Exposed for QA and the release monitor: ok | missing | invalid.
    document.documentElement.dataset.profileLoad = profileState;
  },[profileState]);
  useEffect(() => {
    if (!validId) return;
    const controller = new AbortController();
    setMedia(null);
    setIntroduction(null);
    setOverview(null);
    setSchoolProfile(null);
    setProfileState('loading');
    const apiBase = browserProfileApiBase();
    requestSchoolProfile(apiBase, id, release, controller.signal).then(({profile,status}) => {
      if (controller.signal.aborted) return;
      setSchoolProfile(profile);
      setProfileState(status);
    });
    fetch(`/overviews/${release}/${id}.json`,{signal:controller.signal})
      .then(async r=>r.ok?r.json():null).then(value=>{if(value?.id===id&&value.release===release)setOverview(value);}).catch(()=>{});
    if (introductionIds.includes(id)) {
      fetch(`/content/${release}/${id}.json`, { signal: controller.signal })
        .then(async response => response.ok ? response.json() : null)
        .then(value => { if (value?.release === release && value.id === id) setIntroduction(value); })
        .catch(() => { /* Optional editorial content: retain the source description. */ });
    }
    const schoolMediaUrl = mediaUrl.replace(/\/manifest\.json$/, `/universities/${id}.json`);
    fetch(schoolMediaUrl, { signal: controller.signal })
      .then(async (response) => (response.ok ? response.json() : null))
      .then((value) => {
        if (value?.release === release && value.id === id)
          setMedia({ logo: value.logo || null, hero: value.hero || null });
      })
      .catch(() => {
        /* Images are optional; profile remains usable offline. */
      });
    fetch(`${baseUrl}/universities/${id}.json`, { signal: controller.signal })
      .then(async (response) => {
        if (response.status === 404) throw new Error("missing");
        if (!response.ok) throw new Error("network");
        return response.json();
      })
      .then((value) => {
        if (
          value.release !== release ||
          value.university?.id !== id ||
          !value.profiles?.[locale]
        )
          throw new Error("invalid");
        if (controller.signal.aborted) return;
        setData(value);
        document.title = `${value.profiles[locale].name} · UniRank`;
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message === 'missing' ? 'missing' : 'failed');
      });
    return () => controller.abort();
  }, [id, validId, locale, baseUrl, mediaUrl, release, attempt, introductionIds]);
  if (!validId || error)
    return (
      <section className="py-16">
        <p role="alert" className="mb-5">{copy[error ?? 'missing']}</p>
        {error === 'failed' && <button
          className="rounded border border-line px-4 py-2"
          onClick={() => { setError(undefined); setAttempt(n => n + 1); }}
        >
          {labels(language).retry}
        </button>}
      </section>
    );
  if (!data) return <SchoolLoading message={copy.loading} />;
  const u = data.university,
    p = data.profiles[locale];
  // Japanese pages keep catalog prose in English and take the introduction and
  // facts from the ja profile, so headings and metadata stay honest.
  const shown = language === 'ja' ? data.profiles.en : p;
  // Same rule as the static page: prefer the catalogue name for the locale, then
  // the profile's own name fact, so a ja page is not titled in English.
  const heroName =
    (u.names as Record<string, string | undefined>)[language] ||
    (schoolProfile ? profileDisplayName(schoolProfile, language, '', u.names.en) : '') ||
    shown.name;
  const country = u.countryCode
    ? new Intl.DisplayNames([language], { type: "region" }).of(u.countryCode)
    : "";
  const school = schoolFor(u.id);
  const rank = displayRank(u);
  return (
    <>
      <SchoolHeader name={heroName} id={u.id} englishName={u.names.en} country={country || ""}
        qid={id} rank={rank} socialVersion={socialVersions[id]}
        locale={language} description={shown.description} descriptionLanguage={shown.descriptionLanguage}
        website={shown.website} media={media} introduction={introduction} polishedSummary={zh?overview?.polish?.summary:undefined}
        showSummary={false} />
      <SchoolContents locale={language} />
      <SchoolProfileView profile={schoolProfile} locale={language}
        catalog={shown} qid={id} release={release} overview={overview} refresh={false} />
      {u.countryCode === 'CN' && <SchoolDegrees id={u.id} locale={language} />}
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
      <SchoolNews id={u.id} locale={language} apiBase={import.meta.env.PUBLIC_NEWS_API_BASE} />
      <SchoolCourses id={u.id} locale={language} />
      <SchoolMetrics university={u} locale={language} rank={rank} />
      {alumniBase && alumniIds?.includes(id) && <Alumni id={id} base={alumniBase} language={language} />}
    </>
  );
}
