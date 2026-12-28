import '../styles/school-detail.css';
import { useEffect, useState } from 'react';
import { schoolInitial } from '../lib/school-detail.mjs';
import { ArrowUpRight, Globe2 } from 'lucide-react';
import type { Locale, UniversityMedia } from '../lib/catalog-types';
import { requestSocialLinks, validSocialLinks, type SocialLink } from '../lib/school-social.mjs';
import CampusPhoto from './CampusPhoto';
import { campusDisplay } from '../lib/campus-display.mjs';
import { coverCredit } from '../lib/nearby-credits.mjs';

export interface Introduction {
  release: string;
  id: string;
  sourceSnapshot: string;
  introductions: Record<Locale, { text: string; sources: string[] }>;
  sourceUrls: string[];
}

const labels = {
  zh: { overview: '学校概览', site: '学校官网', rank: '本站名次', social: '学校官方账号', open: '在新标签页打开' },
  en: { overview: 'University overview', site: 'University website', rank: 'Site rank', social: 'Official university accounts', open: 'opens in a new tab' },
  ja: { overview: '大学概要', site: '大学公式サイト', rank: 'サイト順位', social: '大学公式アカウント', open: '新しいタブで開く' },
};

function SocialLinks({ qid, version, initial, locale }: {
  qid: string; version?: string; initial?: SocialLink[]; locale: keyof typeof labels;
}) {
  const [result, setResult] = useState<SocialLink[]>([]);
  useEffect(() => {
    if (!version) return;
    const controller = new AbortController();
    requestSocialLinks(qid, version, controller.signal).then(links => {
      if (!controller.signal.aborted) setResult(links);
    });
    return () => controller.abort();
  }, [qid, version]);
  const links = initial ?? result;
  if (!validSocialLinks(links)) return null;
  const copy = labels[locale];
  const names = { youtube: 'YouTube', x: 'X', instagram: 'Instagram', facebook: 'Facebook',
    bilibili: locale === 'zh' ? '哔哩哔哩' : 'Bilibili', weibo: locale === 'zh' ? '微博' : 'Weibo' };
  return (
    <nav aria-label={copy.social} className="school-social">
      {links.map(({platform, canonical_url}) => (
        <a key={platform} href={canonical_url} target="_blank" rel="noopener noreferrer"
          aria-label={`${names[platform]} · ${copy.social} · ${copy.open}`}>
          {names[platform]} <ArrowUpRight size={14} aria-hidden="true" />
        </a>
      ))}
    </nav>
  );
}

export default function SchoolHeader({ id, name, englishName, country, locale, qid, rank, socials, socialVersion,
  description, descriptionLanguage, website, media, introduction, polishedSummary,
  showSummary = true,
}: {
  id: string;
  name: string; englishName: string; country: string; locale: keyof typeof labels;
  qid: string; rank?: number; socials?: SocialLink[]; socialVersion?: string;
  description: string; descriptionLanguage: Locale; website: string | null;
  media?: UniversityMedia | null; introduction?: Introduction | null;
  polishedSummary?: string; showSummary?: boolean;
}) {
  const [failedPhoto, setFailedPhoto] = useState<string>();
  const [failedLogo, setFailedLogo] = useState<string>();
  const copy = labels[locale];
  const photo = media?.hero;
  const availablePhoto = photo && photo.url !== failedPhoto && campusDisplay(id, photo.sha256) !== 'omit'
    ? photo : null;
  const credit = availablePhoto ? coverCredit(id, availablePhoto) : null;
  const logo = media?.logo?.url && media.logo.url !== failedLogo ? media.logo : null;
  const initial = logo ? '' : schoolInitial(name);
  const summary = polishedSummary || introduction?.introductions[locale === 'ja' ? 'en' : locale]?.text;
  return (
    <section className={`school-cover relative my-7 isolate overflow-hidden md:my-9 ${availablePhoto ? 'has-campus' : ''} ${availablePhoto && logo ? 'full-cover' : ''}`}
      aria-label={copy.overview}>
      {availablePhoto && <CampusPhoto school={id} digest={availablePhoto.sha256} frame="cover"
        key={availablePhoto.url} src={availablePhoto.url} width={availablePhoto.width} height={availablePhoto.height}
        alt="" aria-hidden="true" fetchPriority="high" decoding="async"
        className="absolute inset-0 -z-20 h-full w-full object-cover"
        style={{ objectPosition: availablePhoto.width < availablePhoto.height ? 'center 48%' : 'center' }}
        onError={() => setFailedPhoto(availablePhoto.url)} />}
      <div className="school-identity">
        {country && <p className="school-country">{country}</p>}
        {logo ? <img key={logo.url} className={logo.width >= logo.height * 1.6 ? 'school-mark is-wide' : 'school-mark'}
          src={logo.url} alt="" aria-hidden="true"
          width={logo.width} height={logo.height} decoding="async"
          ref={img => { if (img?.complete && !img.naturalWidth) setFailedLogo(logo.url); }}
          onError={() => setFailedLogo(logo.url)} /> :
          initial && <span className="school-mark school-initial display" aria-hidden="true">{initial}</span>}
        <div className="school-name">
          <h1 className="display">{name}</h1>
          {rank !== undefined && <div className="school-rank">
            <span>UniRank<small>{copy.rank}</small></span>
            <strong>#{rank}</strong>
          </div>}
        </div>
        {locale === 'zh' && englishName && englishName !== name &&
          <p className="school-alias" lang="en">{englishName}</p>}
        {showSummary && <p lang={summary ? locale : descriptionLanguage} className="mt-6 max-w-2xl text-sm leading-7">
          {summary || description}
        </p>}
        {website && <a href={website} target="_blank" rel="noopener noreferrer" className="school-site">
          <Globe2 size={16} aria-hidden="true" />{copy.site}<ArrowUpRight size={16} aria-hidden="true" />
        </a>}
        <SocialLinks key={`${qid}/${socialVersion}`} qid={qid} version={socialVersion} initial={socials} locale={locale} />
      </div>
      {credit && <p data-photo-credit className="bg-ink px-6 py-2 text-sm leading-6 wrap-anywhere sm:px-10 md:px-12">
        <a href={credit.source} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.author}</a>
        {' · '}
        <a href={credit.licenseUrl} target="_blank" rel="noreferrer" className="underline underline-offset-4">{credit.license}</a>
      </p>}
    </section>
  );
}
