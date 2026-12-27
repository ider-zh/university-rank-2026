import { useEffect, useRef, useState, type MouseEvent } from "react";
import { ArrowDown, Link2, Trophy, X } from "lucide-react";
import { METRICS, metricLabels, type Locale, type CatalogUniversity } from "../lib/catalog-types";
import { localizedName } from "../lib/locale-routing.mjs";
import { COMPARISON_LIMIT, comparisonScores, points } from "../lib/ranking-display";
import { comparisonLink } from "../lib/ranking-links";
import SchoolLogo from "./SchoolLogo";

type Props = {
  locale: Locale | "ja";
  schools: CatalogUniversity[];
  logos: Record<string, string>;
  fullNotice: boolean;
  schoolLink: (id: string) => string;
  remove: (id: string) => void;
  clear: () => void;
};

const labels = {
  zh: {
    selected: "已选",
    title: "大学对比",
    open: "查看对比",
    clear: "清空",
    remove: "移除",
    dimension: "本站综合榜",
    region: "国家或地区",
    rank: "本站综合名次",
    score: "本站综合总分",
    copy: "复制对比链接",
    copied: "对比链接已复制",
    manual: "选中链接后复制",
    link: "对比链接",
    best: "本项最高",
    limit: "已选满 4 所，请先移除一所",
  },
  en: {
    selected: "Selected",
    title: "Compare universities",
    open: "View comparison",
    clear: "Clear",
    remove: "Remove",
    dimension: "UniRank overall",
    region: "Country or region",
    rank: "UniRank overall rank",
    score: "UniRank overall score",
    copy: "Copy comparison link",
    copied: "Comparison link copied",
    manual: "Select and copy the link",
    link: "Comparison link",
    best: "Highest in this metric",
    limit: "4 selected. Remove one to add another.",
  },
  ja: {
    selected: "選択中",
    title: "大学比較",
    open: "比較を見る",
    clear: "クリア",
    remove: "削除",
    dimension: "サイト総合ランキング",
    region: "国・地域",
    rank: "サイト総合順位",
    score: "サイト総合得点",
    copy: "比較リンクをコピー",
    copied: "比較リンクをコピーしました",
    manual: "リンクを選択してコピー",
    link: "比較リンク",
    best: "この指標で最高",
    limit: "4校を選択中です。1校外すと追加できます。",
  },
};

function CopyComparison({ locale, schools }: Pick<Props, "locale" | "schools">) {
  const text = labels[locale];
  const [status, setStatus] = useState<"idle" | "copied" | "manual">("idle");
  const link = useRef<HTMLTextAreaElement>(null);
  const url = comparisonLink(locale, schools.map(s => s.id),
    typeof location === "undefined" || location.protocol === "file:" ? "https://www.unirank.net" : location.origin);

  useEffect(() => {
    if (status !== "copied") return;
    const timer = window.setTimeout(() => setStatus("idle"), 3000);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      setStatus("copied");
    } catch {
      setStatus("manual");
      requestAnimationFrame(() => {
        link.current?.focus();
        link.current?.select();
      });
    }
  }
  return (
    <div className="comparison-link">
      <button type="button" onClick={copy}>
        <Link2 size={16} aria-hidden="true" />{text.copy}
      </button>
      <span role="status">{status === "copied" ? text.copied : status === "manual" ? text.manual : ""}</span>
      {status === "manual" && (
        <textarea ref={link} aria-label={text.link} rows={1} value={url} readOnly
          onFocus={e => e.target.select()} onClick={e => e.currentTarget.select()} />
      )}
    </div>
  );
}

export default function RankingComparison({ locale, schools, logos, fullNotice, schoolLink, remove, clear }: Props) {
  const heading = useRef<HTMLHeadingElement>(null);
  const text = labels[locale];
  const names = metricLabels[locale];
  if (!schools.length) return null;

  function viewComparison() {
    heading.current?.focus({ preventScroll: true });
    heading.current?.scrollIntoView({ block: "start" });
  }

  function removeSchool(event: MouseEvent<HTMLButtonElement>) {
    const button = event.currentTarget;
    const buttons = Array.from(button.closest("ul, thead")!.querySelectorAll("button"));
    const index = buttons.indexOf(button);
    const next = buttons[index + 1] || buttons[index - 1];
    next?.focus();
    remove(button.value);
  }

  const regions = new Intl.DisplayNames([locale], { type: "region" });
  const facts = [
    { label: text.region, values: schools.map(s =>
      s.countryCode && /^[A-Z]{2}$/.test(s.countryCode) ? regions.of(s.countryCode) : undefined) },
    { label: text.rank, values: schools.map(({ siteRank }) =>
      siteRank && Number.isInteger(siteRank) && siteRank > 0 ? siteRank.toLocaleString(locale) : undefined) },
    { label: text.score, values: schools.map(s => points(s.sourceScore)?.toFixed(2)) },
  ];
  const count = schools.length + "/" + COMPARISON_LIMIT;
  return (
    <>
      <div className="compare-bar" role="group" aria-label={text.title}>
        <span className="compare-count" role="status">
          {text.selected} <strong>{count}</strong>
        </span>
        <ul>
          {schools.map((school) => {
            const name = localizedName(school.names, locale);
            return (
              <li key={school.id}>
                <SchoolLogo url={logos[school.id]} name={name} locale={locale} decorative />
                <span className="compare-short-name" title={name}>
                  {name}
                </span>
                <button
                  type="button"
                  aria-label={text.remove + " " + name}
                  value={school.id}
                  onClick={removeSchool}
                >
                  <X size={15} aria-hidden="true" />
                </button>
              </li>
            );
          })}
        </ul>
        <button
          className="compare-jump"
          type="button"
          onClick={viewComparison}
          aria-controls="school-comparison"
        >
          {text.open} <ArrowDown size={16} aria-hidden="true" />
        </button>
        {fullNotice && (
          <span className="compare-notice" role="alert">
            {text.limit}
          </span>
        )}
      </div>
      <section id="school-comparison" aria-labelledby="compare-title">
        <div className="compare-heading">
          <h3 id="compare-title" className="display" ref={heading} tabIndex={-1}>
            {text.title} <span>{count}</span>
          </h3>
          <button type="button" onClick={clear}>
            {text.clear}
          </button>
        </div>
        <CopyComparison key={schools.map(s => s.id).join(",")} schools={schools} locale={locale} />
        <div className="compare-scroll" role="region" aria-label={text.dimension} tabIndex={0}>
          <table>
            <thead>
              <tr>
                <th scope="col">{text.dimension}</th>
                {schools.map((school) => {
                  const name = localizedName(school.names, locale);
                  return (
                    <th key={school.id} scope="col">
                      <SchoolLogo url={logos[school.id]} name={name} locale={locale} decorative />
                      <a className="compare-school" href={schoolLink(school.id)}>{name}</a>
                      <button
                        type="button"
                        value={school.id}
                        aria-label={text.remove + " " + name}
                        onClick={removeSchool}
                      >
                        <X size={15} aria-hidden="true" />
                      </button>
                    </th>
                  );
                })}
              </tr>
            </thead>
            <tbody className="compare-facts">
              {facts.map(({ label, values }) => values.some(value => value !== undefined) && (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  {schools.map((s, i) => <td key={s.id}>{values[i] ?? "—"}</td>)}
                </tr>
              ))}
            </tbody>
            <tbody>
              {METRICS.map((key) => {
                const row = comparisonScores(schools.map((u) => u.metrics?.[key]));
                if (!row.some((score) => score.label !== undefined)) return null;
                return (
                  <tr key={key}>
                    <th scope="row">{names[key]}</th>
                    {schools.map((school, i) => (
                      <td key={school.id} className={row[i].highest ? "metric-best" : undefined}>
                        {row[i].highest && (
                          <>
                            <Trophy size={14} strokeWidth={1.9} aria-hidden="true" />
                            <span className="sr-only">{text.best} </span>
                          </>
                        )}
                        {row[i].label ?? "—"}
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
