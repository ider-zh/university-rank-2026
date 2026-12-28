import CampusPhoto from './CampusPhoto';
import { campusDisplay } from '../lib/campus-display.mjs';
import { useState } from "react";
import SchoolLogo from "./SchoolLogo";
import { coverCredit } from "../lib/nearby-credits.mjs";
import type { Locale, UniversityMedia } from "../lib/catalog-types";

export interface Introduction {
  release: string;
  id: string;
  sourceSnapshot: string;
  introductions: Record<Locale, { text: string; sources: string[] }>;
  sourceUrls: string[];
}

export default function SchoolHeader({ id, name, englishName, country, locale,
  description, descriptionLanguage, website, media, introduction, polishedSummary,
  showSummary = true,
}: {
  id: string; name: string; englishName: string; country: string; locale: Locale;
  description: string; descriptionLanguage: Locale; website: string | null;
  media?: UniversityMedia | null; introduction?: Introduction | null;
  polishedSummary?: string;
  /** Off when the school profile at the top of the page already carries the introduction. */
  showSummary?: boolean;
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const zh = locale === "zh";
  const photo = media?.hero;
  const available = photo && failedUrl !== photo.url && campusDisplay(id, photo.sha256) !== 'omit';
  const credit = available ? coverCredit(id, photo) : null;
  const summary = polishedSummary || introduction?.introductions[locale]?.text;
  return (
    <section className="school-cover relative my-7 isolate overflow-hidden bg-ink text-white md:my-9" aria-label={zh ? "学校概览" : "University overview"}>
      {available && <CampusPhoto school={id} digest={photo.sha256} frame="cover" src={photo.url} width={photo.width} height={photo.height}
        alt="" aria-hidden="true" fetchPriority="high" decoding="async"
        className="absolute inset-0 -z-20 h-full w-full object-cover"
        style={{ objectPosition: photo.width < photo.height ? "center 48%" : "center" }}
        onError={() => setFailedUrl(photo.url)} />}
      <div className="absolute inset-0 -z-10 bg-gradient-to-r from-[#152534]/95 via-[#152534]/85 to-[#152534]/30" />
      <div className="absolute inset-0 -z-10 bg-gradient-to-t from-[#152534]/75 via-transparent to-transparent" />
      <div className="flex min-h-[420px] flex-col justify-center px-6 py-9 sm:px-10 md:min-h-[470px] md:px-12 md:py-12">
        <div className="flex items-start justify-between gap-5">
          <div className="max-w-3xl">
            <p className="mb-5 text-xs tracking-widest text-white/75">{country}</p>
            <h1 className="display text-4xl leading-tight [overflow-wrap:anywhere] md:text-5xl">{name}</h1>
            {zh && <p className="mt-3 text-base text-white/80 md:text-lg">{englishName}</p>}
          </div>
          <div className="hidden shrink-0 sm:block"><SchoolLogo url={media?.logo?.url} name={name} locale={locale} large /></div>
        </div>
        {showSummary && <div className="mt-6 max-w-2xl">
          <p lang={summary ? locale : descriptionLanguage} className="text-sm leading-7 text-white/95 md:text-base md:leading-8">
            {summary || description}
          </p>
        </div>}
        <div className="mt-7 flex flex-wrap items-center gap-5 text-sm">
          <div className="sm:hidden"><SchoolLogo url={media?.logo?.url} name={name} locale={locale} /></div>
          {website && <a href={website} target="_blank" rel="noreferrer" className="border-b border-white/50 pb-1">{zh ? "学校官网" : "University website"} ↗</a>}
        </div>
      </div>
      {credit && <p data-photo-credit className="bg-ink px-6 py-2 text-sm leading-6 wrap-anywhere sm:px-10 md:px-12">
        <a href={credit.source} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.author}</a>
        {" · "}
        <a href={credit.licenseUrl} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.license}</a>
      </p>}
    </section>
  );
}
