import type { Introduction } from './SchoolHeader';
import type { CatalogProfile } from '../lib/catalog-types';
import { copyFor } from '../lib/school-profile.mjs';
import type { ProfileLocale, SchoolProfile } from '../lib/school-profile-types';
import { overviewText, type Overview } from './SchoolOverview';
import Markdown, { MarkdownLines } from './Markdown';

const VISIBLE_FIELDS = 8;

/**
 * Wikipedia-style profile header: the three-language introduction is the main
 * text at the top of the school page, with the structured facts box beside it.
 */
export default function SchoolProfileView({
  profile,
  locale,
  catalog, qid, overview, introduction,
}: {
  profile: SchoolProfile | null;
  locale: ProfileLocale;
  catalog: CatalogProfile;
  qid: string;
  overview: Overview | null | undefined;
  introduction: Introduction | null;
}) {
  const copy = copyFor(locale);
  const entry = profile?.locales[locale];
  const generated = entry?.infobox;
  const catalogFacts = !generated?.length;
  const fields = catalogFacts ? catalog.infobox.map(f => ({
    key:f.key, label:f.label, valueMd:f.value
  })) : generated;
  const {paragraphs,language} = overviewText(overview, locale);
  const translated = introduction?.introductions[locale]?.text;
  const fallback = introduction?.introductions.en?.text;
  const originalLanguage = catalog.descriptionLanguage || 'en';
  const fromCatalog = originalLanguage === locale && catalog.description;
  const [prose,proseLanguage]:[string[],ProfileLocale] = language === locale && paragraphs.length ? [paragraphs,language]
    : translated ? [[translated],locale]
    : fromCatalog ? [[fromCatalog],locale]
    : paragraphs.length ? [paragraphs,language]
    : fallback ? [[fallback],'en']
    : [[catalog.description],originalLanguage];
  const entryLanguage = entry && entry.descriptionMd === profile?.locales.en.descriptionMd ? 'en' : locale;
  const useProfile = entry && (entryLanguage === locale || proseLanguage !== locale);
  const text = useProfile ? entry.descriptionMd : prose.join('');
  // Short entries use the full width for facts instead of leaving an empty column.
  const sideBySide = fields.length > 0 && text.length >= (proseLanguage === 'en' ? 1000 : 480);
  const factsLayout = sideBySide ? '' : 'md:grid md:grid-cols-2 xl:grid-cols-3';
  const visible = fields.slice(0, VISIBLE_FIELDS);
  const rest = fields.slice(VISIBLE_FIELDS);
  const row = (field: (typeof fields)[number]) => (
    <div
      key={field.key}
      data-profile-field={field.key}
      lang={catalogFacts ? catalog.infobox.find(f => f.key === field.key)?.language
        : profile?.locales.en.infobox.some(f => f.key === field.key && f.label === field.label && f.valueMd === field.valueMd) ? 'en' : locale}
      className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-3 border-b border-line/60 px-4 py-3 text-sm leading-6 last:border-b-0"
    >
      <dt className="font-medium text-ink/80">{field.label}</dt>
      <dd className="min-w-0 wrap-anywhere text-muted">
        {catalogFacts ? <span className="whitespace-pre-line">{field.valueMd}</span> : field.key === 'website' ? (
          <a
            href={/^https?:\/\//i.test(field.valueMd) ? field.valueMd : undefined}
            target="_blank"
            rel="noreferrer"
            className="break-all underline-offset-4 hover:underline"
          >
            {field.valueMd}
          </a>
        ) : (
          <MarkdownLines text={field.valueMd} />
        )}
      </dd>
    </div>
  );
  return (
    <section
      data-school-profile={qid}
      data-profile-schema={profile?.schemaVersion ?? 'catalog'}
      data-profile-locale={locale} data-facts={catalogFacts ? 'catalog' : 'workflow'}
      lang={locale}
      aria-labelledby="school-intro-heading"
      className="mt-8 border-t border-line py-8 md:mt-10"
    >
      <div className={sideBySide ? 'lg:grid lg:grid-cols-[minmax(0,1fr)_20rem] lg:items-start lg:gap-10' : ''}>
        <div className="min-w-0 wrap-anywhere">
          <h2 id="school-intro-heading" className="mb-4 text-lg font-semibold">
            {copy.introHeading}
          </h2>
          {useProfile ? <div lang={entryLanguage}><Markdown text={entry.descriptionMd}
            className="max-w-4xl text-sm leading-8 text-ink/90 md:text-base md:leading-8" /></div>
            : <div lang={proseLanguage} className="max-w-4xl space-y-4 text-sm leading-8 text-ink/90 md:text-base md:leading-8">
                {prose.map((paragraph, i) => <p key={i}>{paragraph}</p>)}
              </div>}
        </div>
        {fields.length > 0 && <aside className={sideBySide ? 'min-w-0 mt-8 lg:mt-0' : 'min-w-0 mt-8'} lang={catalogFacts ? catalog.descriptionLanguage : locale}>
          <div className="border border-line bg-white/70">
            <p className="border-b border-line bg-ink/[0.04] px-4 py-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">
              {copy.infoboxHeading}
            </p>
            <dl className={factsLayout}>{visible.map(row)}</dl>
            {rest.length > 0 && (
              <details className="border-t border-line">
                <summary className="cursor-pointer px-4 py-3 text-xs font-medium">
                  {copy.more}（{rest.length}）
                </summary>
                <dl className={factsLayout}>{rest.map(row)}</dl>
              </details>
            )}
          </div>
        </aside>}
      </div>
    </section>
  );
}