import { externalRank } from '../lib/external-rank.mjs';
import { Trophy } from 'lucide-react';
import type { CatalogProfile, Locale } from "../lib/catalog-types";

/**
 * `full` renders the catalog infobox fields and the recorded rankings.
 * `rankings-only` is used when a school profile supplies the facts box, so the
 * recorded rankings stay on the page without duplicating fields.
 */
export default function Infobox({
  profile,
  locale,
  mode = "full",
}: {
  profile: CatalogProfile;
  locale: Locale | 'ja';
  mode?: "full" | "rankings-only";
}) {
  const showFields = mode === "full" && profile.infobox.length > 0;
  if (!showFields && !profile.externalRankings.length) return null;
  const zh = locale === "zh";
  const title = zh ? "其他排名" : locale === 'ja' ? 'その他のランキング' : "Other rankings";
  const renderFields = (fields: CatalogProfile["infobox"]) => (
    <dl className="grid gap-x-10 md:grid-cols-2">
      {fields.map((field) => (
        <div
          key={field.key}
          className="fact-row flex flex-wrap items-baseline gap-x-4 gap-y-1 border-b border-line/60 py-4 text-sm leading-7"
        >
          <dt className="w-28 max-w-full wrap-anywhere font-medium">{field.label}</dt>
          <dd
            className="min-w-0 flex-[1_1_10rem] whitespace-pre-line wrap-anywhere text-muted"
            lang={field.language}
          >
            {field.value.length > 240 ? (
              <details>
                <summary>
                  {field.value.slice(0, 100)}…{" "}
                  <span className="text-xs underline">
                    {zh ? "展开" : locale === "ja" ? "詳しく見る" : "More"}
                  </span>
                </summary>
                <p className="mt-2">{field.value}</p>
              </details>
            ) : (
              field.value
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
  return (
    <section id="other-rankings" data-school-section={profile.externalRankings.length ? title : undefined}
      className="border-t border-line py-9"
      aria-labelledby={showFields ? "infobox-heading" : "rankings-heading"}
    >
      {showFields && (
        <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 id="infobox-heading" className="text-lg font-semibold">
              {zh ? "学校与校园信息" : locale === "ja" ? "大学とキャンパスの基本情報" : "University & campus facts"}
            </h2>
          </div>
          {renderFields(profile.infobox.slice(0, 8))}
          {profile.infobox.length > 8 && (
            <details className="mt-4">
              <summary className="text-sm font-medium">
                {zh
                  ? `更多学校信息（${profile.infobox.length - 8} 项）`
                  : locale === "ja" ? `その他の基本情報（${profile.infobox.length - 8} 件）`
                  : `More university facts (${profile.infobox.length - 8})`}
              </summary>
              {renderFields(profile.infobox.slice(8))}
            </details>
          )}
        </>
      )}
      {profile.externalRankings.length > 0 && (
        <div className={showFields ? "mt-7" : undefined}>
          <h2
            id="rankings-heading"
            className={showFields ? "mb-3 text-sm font-semibold" : "mb-4 text-lg font-semibold"}
          >
            <Trophy className="school-icon" aria-hidden="true" />{title}
          </h2>
          <div className="external-ranks">
            {profile.externalRankings.map((row, index) => {
              const { rank, year } = externalRank(row);
              return (
                <div key={row.publisher + index}>
                  <p>{row.publisher}{year && <span> · {year}</span>}</p>
                  <p className="display">{rank}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
