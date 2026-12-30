import CampusPhoto from './CampusPhoto';
import { useSite } from './Site';
import { useState } from "react";
import SchoolLogo from "./SchoolLogo";
import { SocialAccounts } from './SchoolMedia';
import type { Account } from '../lib/school-media';
import { coverCredit, hasPlacement } from "../lib/nearby-credits.mjs";
import type { Locale, UniversityMedia } from "../lib/catalog-types";

export interface Introduction {
  release: string;
  id: string;
  introductions: Partial<Record<Locale | "ja", { text:string }>>;
}

export default function SchoolHeader({ id, name, nameLanguage, englishName, country, locale,
  website, media, owners,
}: {
  id: string; name: string; nameLanguage: Locale | "ja"; englishName: string; country: string; locale: Locale | "ja";
  website: string | null;
  owners: Account[];
  media?: UniversityMedia | null;
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const zh = locale === "zh";
  const site = useSite();
  const photo = media?.hero;
  const eligible = photo && failedUrl !== photo.url && site.display[id]?.[photo.sha256 ?? ''] !== 'omit';
  const credit = eligible ? coverCredit(site.nearby, id, photo) : null;
  const available = eligible && (!hasPlacement(site.nearby,id,photo.sha256) || credit);
  return (
    <section className="school-cover relative my-7 isolate overflow-hidden bg-ink text-white md:my-9" aria-label={zh ? "学校概览" : locale === "ja" ? "大学概要" : "University overview"}>
      {available && <CampusPhoto school={id} digest={photo.sha256} frame="cover" src={photo.url} width={photo.width} height={photo.height}
        alt="" aria-hidden="true" fetchPriority="high" decoding="async"
        className="absolute inset-0 -z-20 h-full w-full object-cover"
        style={{ objectPosition: photo.width < photo.height ? "center 48%" : "center" }}
        onError={() => setFailedUrl(photo.url)} />}
      <div className="absolute inset-0 -z-10 bg-gradient-to-r from-[#152534]/95 via-[#152534]/85 to-[#152534]/30" />
      <div className="absolute inset-0 -z-10 bg-gradient-to-t from-[#152534]/75 via-transparent to-transparent" />
      <div className={'flex flex-col justify-center px-6 py-9 sm:px-10 md:px-12 md:py-12 ' + (available ? 'min-h-[420px] md:min-h-[470px]' : '')}>
        <div className="flex items-start justify-between gap-5">
          <div className="max-w-3xl">
            <p className="mb-5 text-xs tracking-widest text-white/75">{country}</p>
            <h1 lang={nameLanguage} className="display text-4xl leading-tight [overflow-wrap:anywhere] md:text-5xl">{name}</h1>
            {zh && name !== englishName && <p lang="en" className="mt-3 text-base text-white/80 md:text-lg">{englishName}</p>}
          </div>
          <div className="hidden shrink-0 sm:block"><SchoolLogo url={media?.logo?.url} name={name} locale={locale} large /></div>
        </div>
        <div className="mt-7 flex flex-wrap items-center gap-5 text-sm">
          <div className="sm:hidden"><SchoolLogo url={media?.logo?.url} name={name} locale={locale} /></div>
          {website && /^https?:\/\//i.test(website) && <a href={website} target="_blank" rel="noreferrer" className="border-b border-white/50 pb-1">{zh ? "学校官网" : locale === "ja" ? "大学公式サイト" : "University website"} ↗</a>}
        </div>
        <SocialAccounts list={owners} locale={locale} />
      </div>
      {credit && <p data-photo-credit className="bg-ink px-6 py-2 text-sm leading-6 wrap-anywhere sm:px-10 md:px-12">
        <a href={credit.source} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.author}</a>
        {" · "}
        <a href={credit.licenseUrl} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.license}</a>
      </p>}
    </section>
  );
}
