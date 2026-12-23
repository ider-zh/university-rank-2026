import { useEffect, useState } from 'react';
import { browserProfileApiBase } from '../lib/runtime-config.mjs';
import type { CatalogProfile } from '../lib/catalog-types';
import { copyFor, requestSchoolProfile } from '../lib/school-profile.mjs';
import type { ProfileLocale, SchoolProfile } from '../lib/school-profile-types';
import Markdown, { MarkdownLines } from './Markdown';

const VISIBLE_FIELDS = 8;

/**
 * Wikipedia-style profile header: the three-language introduction is the main
 * text at the top of the school page, with the structured facts box beside it.
 */
export default function SchoolProfileView({
  profile,
  locale,
  sample = false,
  catalog, qid, release, fallbackText, refresh = false,
}: {
  profile: SchoolProfile | null;
  locale: ProfileLocale;
  sample?: boolean;
  catalog: CatalogProfile;
  qid: string;
  release: string;
  fallbackText: string;
  refresh?: boolean;
}) {
  const copy = copyFor(locale);
  const [remote, setRemote] = useState<SchoolProfile | null>(null);
  useEffect(() => {
    if (!refresh) return;
    const controller = new AbortController();
    requestSchoolProfile(browserProfileApiBase(), qid, release, controller.signal, false).then(result => {
      if (controller.signal.aborted || !result.profile) return;
      setRemote(result.profile);
      document.documentElement.dataset.profileLoad = 'ok';
    });
    return () => controller.abort();
  }, [refresh, qid, release]);
  const active = remote?.qid === qid && remote.release === release ? remote : profile;
  const entry = active?.locales[locale] ?? active?.locales.en;
  const generated = entry?.infobox.length ? entry.infobox : profile?.locales[locale]?.infobox;
  const catalogFacts = !generated?.length;
  const fields = catalogFacts ? catalog.infobox.map(f => ({
    key:f.key, label:f.label, valueMd:f.value
  })) : generated;
  const visible = fields.slice(0, VISIBLE_FIELDS);
  const rest = fields.slice(VISIBLE_FIELDS);
  const row = (field: (typeof fields)[number]) => (
    <div
      key={field.key}
      data-profile-field={field.key}
      className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-3 border-b border-line/60 px-4 py-3 text-sm leading-6 last:border-b-0"
    >
      <dt className="font-medium text-ink/80">{field.label}</dt>
      <dd className="min-w-0 break-words text-muted">
        {catalogFacts ? <span className="whitespace-pre-line">{field.valueMd}</span> : field.key === 'website' ? (
          <a
            href={field.valueMd}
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
      data-profile-schema={active?.schemaVersion ?? 'catalog'}
      data-profile-locale={locale} data-facts={catalogFacts ? 'catalog' : 'workflow'}
      lang={locale}
      aria-labelledby="school-intro-heading"
      className="mt-8 border-t border-line pt-8 md:mt-10"
    >
      <div className="md:grid md:grid-cols-[minmax(0,1fr)_20rem] md:items-start md:gap-10">
        <div className="min-w-0">
          <div className="mb-4 flex flex-wrap items-center gap-3">
            <h2 id="school-intro-heading" className="text-lg font-semibold">
              {copy.introHeading}
            </h2>
            {sample && (
              <span className="rounded border border-line px-2 py-0.5 text-[10px] tracking-widest text-muted">
                {copy.sample}
              </span>
            )}
          </div>
          {entry ? <Markdown text={entry.descriptionMd}
            className="max-w-3xl text-sm leading-8 text-ink/90 md:text-base md:leading-8" />
            : <p className="max-w-3xl text-sm leading-8 text-ink/90 md:text-base">{fallbackText}</p>}
        </div>
        {fields.length > 0 && <aside className="mt-8 min-w-0 md:mt-0" lang={catalogFacts && locale==='ja'?'en':locale}>
          <div className="border border-line bg-white/70">
            <p className="border-b border-line bg-ink/[0.04] px-4 py-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">
              {copy.infoboxHeading}
            </p>

                <dl>{visible.map(row)}</dl>
                {rest.length > 0 && (
                  <details className="border-t border-line">
                    <summary className="cursor-pointer px-4 py-3 text-xs font-medium">
                      {copy.more}（{rest.length}）
                    </summary>
                    <dl>{rest.map(row)}</dl>
                  </details>
                )}

          </div>
        </aside>}
      </div>
    </section>
  );
}