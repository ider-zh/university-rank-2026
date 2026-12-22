import { useEffect, useState } from "react";
import Infobox from "./Infobox";
import SchoolHeader, { type Introduction } from "./SchoolHeader";
import SchoolOverview,{overviewTeaser,type Overview} from './SchoolOverview';
import SchoolNews from './SchoolNews';
import SchoolGallery from './SchoolGallery';
import UsSupplement from './UsSupplement';
import Gaokao from './Gaokao';
import SchoolProfileView from './SchoolProfile';
import { copyFor, profileApiUrl, profileDisplayName, profileUrl, validateSchoolProfile } from '../lib/school-profile.mjs';
import type { SchoolProfile } from '../lib/school-profile-types';
import { schoolFor, schoolByCode, admissionSchools, profilePath } from '../lib/gaokao-schools';
import { gaokaoAllowed } from '../lib/gaokao-gate.mjs';
import { labels, type Language } from '../lib/gaokao-copy';
import {
  METRICS,
  metricLabels,
  type CatalogDetail,
  type Locale,
  type UniversityMedia,
} from "../lib/catalog-types";

const EMPTY_INTRODUCTION_IDS: string[] = [];
const SAMPLE_PROFILE = import.meta.env.PUBLIC_SCHOOL_PROFILE_SAMPLE === 'true';
type ProfileState = 'loading' | 'ok' | 'missing' | 'invalid';
type Props = {
  locale: Language;
  baseUrl: string;
  release: string;
  mediaUrl: string;
  introductionIds?: string[];
};

export default function UniversityDetail(props: Props) {
  const [route, setRoute] = useState<{id:string; code:string}>();
  useEffect(() => {
    const read = () => {
      const query = new URLSearchParams(location.search);
      const id = query.get('id') || '';
      const code = id ? '' : query.get('school') || '';
      if (schoolByCode(code)) {
        location.replace(profilePath(props.locale, code, query));
        return;
      }
      const alternate = document.querySelector<HTMLAnchorElement>('[data-locale-switch]');
      if (alternate) alternate.search = location.search;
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
        location.replace('/' + (locale === 'ja' ? 'zh' : locale) + '/#rankings');
        return;
      }
      document.title = schools[code] + ' · UniRank';
      setTitle(schools[code]);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [code, locale, attempt]);
  if (failed) return <button className="block py-10 underline" onClick={() => { setFailed(false); retry(i => i+1); }}>{t.retry}</button>;
  if (!title) return <p role="status" className="py-10">{t.loading}</p>;
  return <>
    <header className="my-8 border-b-4 border-accent bg-ink p-8 text-white">
      <p className="mb-4 text-sm">{t.profile}</p>
      <h1 className="display text-4xl" lang="zh">{title}</h1>
    </header>
    <Gaokao school={{school_id:Number(code),title}} locale={locale} />
  </>;
}

function CatalogProfile({ id, locale:language, baseUrl, release, mediaUrl, introductionIds = EMPTY_INTRODUCTION_IDS }: Props & {id:string}) {
  const locale: Locale = language === 'ja' ? 'zh' : language;
  const zh = locale === "zh";
  const [data, setData] = useState<CatalogDetail | null>(null);
  const [error, setError] = useState("");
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
    if (!/^Q[1-9]\d*$/.test(id)) {
      setError(
        zh
          ? "请从排名列表选择一所大学。"
          : "Choose a university from the rankings.",
      );
      return;
    }
    const controller = new AbortController();
    setError("");
    setMedia(null);
    setIntroduction(null);
    setOverview(null);
    setSchoolProfile(null);
    setProfileState('loading');
    const apiBase = (import.meta.env as Record<string, string | undefined>).PUBLIC_PROFILE_API_BASE;
    const requestProfile = async () => {
      if (apiBase !== undefined) {
        try {
          const response = await fetch(profileApiUrl(apiBase, id, release), { signal: controller.signal });
          if (response.ok) return { value: await response.json(), viaApi: true };
        } catch (error) {
          if ((error as Error).name === 'AbortError') throw error;
          // The read-only API is optional at runtime; static release files remain the fallback.
        }
      }
      const response = await fetch(profileUrl(release, id), { signal: controller.signal });
      return { value: response.ok ? await response.json() : null, viaApi: false };
    };
    requestProfile()
      .then(({ value, viaApi }) => {
        if (controller.signal.aborted) return;
        if (!value) { setProfileState('missing'); return; }
        const result = validateSchoolProfile(
          value,
          { qid: id, release: viaApi ? value.release : release },
          { fallbackLocale: 'en', allowReleaseFallback: viaApi },
        );
        if (result.ok) { setSchoolProfile(result.profile); setProfileState('ok'); }
        else { setProfileState('invalid'); console.warn('school-profile contract rejected', id, result.issues); }
      })
      .catch((error) => {
        if (!controller.signal.aborted && (error as Error).name !== 'AbortError') setProfileState('missing');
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
        setData(value);
        document.title = `${value.profiles[locale].name} · UniRank`;
      })
      .catch((error) => {
        if (error.name !== "AbortError")
          setError(
            error.message === "missing"
              ? zh
                ? "该记录不在当前学校收录名单中。"
                : "This record is not in the current university selection."
              : zh
                ? "详情加载失败，请重试。"
                : "Unable to load the university. Please retry.",
          );
      });
    return () => controller.abort();
  }, [id, locale, baseUrl, mediaUrl, release, attempt, zh, introductionIds]);
  if (error)
    return (
      <section className="py-16">
        <p role="alert" className="mb-5">
          {error}
        </p>
        <button
          className="rounded border border-line px-4 py-2"
          onClick={() => setAttempt((n) => n + 1)}
        >
          {zh ? "重试" : "Retry"}
        </button>
      </section>
    );
  if (!data)
    return (
      <p role="status" className="py-16 text-muted">
        {zh ? "正在加载大学资料…" : "Loading university details…"}
      </p>
    );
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
  const teaser=overviewTeaser(overview,locale);
  return (
    <>
      <SchoolHeader name={heroName} englishName={u.names.en} country={country || ""}
        locale={locale} description={teaser.text||shown.description} descriptionLanguage={teaser.text?teaser.language:shown.descriptionLanguage}
        website={shown.website} media={media} introduction={introduction} polishedSummary={zh?overview?.polish?.summary:undefined}
        showSummary={!schoolProfile} />
      {schoolProfile
        ? <SchoolProfileView profile={schoolProfile} locale={language} sample={SAMPLE_PROFILE} sourceUrl={shown.wikiUrl} />
        : language === 'ja' && <p lang="ja" className="mt-6 text-sm text-muted">{copyFor('ja').pending}</p>}
      {school && gaokaoAllowed({ locale: language, countryCode: u.countryCode }) && (
        <Gaokao
          school={school}
          locale={language}
          countryCode={u.countryCode}
          profileApiBase={import.meta.env.PUBLIC_PROFILE_API_BASE}
        />
      )}
      {!schoolProfile && <SchoolOverview value={overview} locale={locale} />}
      {['US','PR','GU','VI','AS','MP'].includes(u.countryCode||'')&&<UsSupplement id={u.id} release={release} locale={locale} />}
      <Infobox profile={shown} locale={locale} mode={schoolProfile?'rankings-only':'full'} />
      <SchoolGallery id={u.id} locale={language} release={release} />
      <SchoolNews id={u.id} locale={language} apiBase={import.meta.env.PUBLIC_NEWS_API_BASE} />
      <section className="border-t border-line py-9">
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-lg font-semibold">
            {zh ? "五维表现" : language === 'ja' ? "五つの指標" : "Academic profile"}
          </h2>
          <p className="text-xs text-muted">
            {zh ? "本站名次" : language === 'ja' ? "サイト順位" : "Site rank"} {u.siteRank ?? u.sourceRank} ·{" "}
            {zh ? "综合分" : language === 'ja' ? "総合スコア" : "Score"} {(u.sourceScore * 100).toFixed(2)}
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
                {(u.metrics[key] * 100).toFixed(2)}
              </p>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
