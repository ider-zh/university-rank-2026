import { copyFor } from '../lib/school-profile.mjs';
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
  sourceUrl,
}: {
  profile: SchoolProfile;
  locale: ProfileLocale;
  sample?: boolean;
  sourceUrl?: string | null;
}) {
  const copy = copyFor(locale);
  const entry = profile.locales[locale];
  if (!entry) return null;
  const visible = entry.infobox.slice(0, VISIBLE_FIELDS);
  const rest = entry.infobox.slice(VISIBLE_FIELDS);
  const row = (field: (typeof entry.infobox)[number]) => (
    <div
      key={field.key}
      data-profile-field={field.key}
      className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-3 border-b border-line/60 px-4 py-3 text-sm leading-6 last:border-b-0"
    >
      <dt className="font-medium text-ink/80">{field.label}</dt>
      <dd className="min-w-0 break-words text-muted">
        {field.key === 'website' ? (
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
      data-school-profile={profile.qid}
      data-profile-schema={profile.schemaVersion}
      data-profile-locale={locale}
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
          <Markdown
            text={entry.descriptionMd}
            className="max-w-3xl text-sm leading-8 text-ink/90 md:text-base md:leading-8"
          />
          <p className="mt-5 max-w-3xl text-xs leading-6 text-muted">
            {copy.sourceNote}
            {sourceUrl && (
              <>
                {' · '}
                <a
                  href={sourceUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="underline underline-offset-4"
                >
                  {locale === 'zh' ? '百科来源与修订历史' : locale === 'ja' ? '出典と版履歴' : 'Source and revision history'}
                </a>
              </>
            )}
          </p>
        </div>
        <aside className="mt-8 md:mt-0">
          <div className="border border-line bg-white/70">
            <p className="border-b border-line bg-ink/[0.04] px-4 py-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">
              {copy.infoboxHeading}
            </p>
            {entry.infobox.length ? (
              <>
                <dl>{visible.map(row)}</dl>
                {rest.length > 0 && (
                  <details className="border-t border-line">
                    <summary className="cursor-pointer px-4 py-3 text-xs font-medium">
                      {copy.more}（{rest.length}）
                    </summary>
                    <dl>{rest.map(row)}</dl>
                  </details>
                )}
              </>
            ) : (
              <p className="px-4 py-3 text-sm leading-6 text-muted">{copy.emptyInfobox}</p>
            )}
          </div>
        </aside>
      </div>
    </section>
  );
}