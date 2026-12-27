import { useRef, type MouseEvent } from "react";
import { ArrowDown, Trophy, X } from "lucide-react";
import { METRICS, metricLabels, type Locale, type CatalogUniversity } from "../lib/catalog-types";
import { localizedName } from "../lib/locale-routing.mjs";
import { COMPARISON_LIMIT, comparisonScores } from "../lib/ranking-display";
import SchoolLogo from "./SchoolLogo";

type Props = {
  locale: Locale | "ja";
  schools: CatalogUniversity[];
  logos: Record<string, string>;
  fullNotice: boolean;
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
    dimension: "综合榜五维",
    best: "本项最高",
    limit: "已选满 4 所，请先移除一所",
  },
  en: {
    selected: "Selected",
    title: "Compare universities",
    open: "View comparison",
    clear: "Clear",
    remove: "Remove",
    dimension: "Overall metrics",
    best: "Highest in this metric",
    limit: "4 selected. Remove one to add another.",
  },
  ja: {
    selected: "選択中",
    title: "大学比較",
    open: "比較を見る",
    clear: "クリア",
    remove: "削除",
    dimension: "総合評価の指標",
    best: "この指標で最高",
    limit: "4校を選択中です。1校外すと追加できます。",
  },
};

export default function RankingComparison({ locale, schools, logos, fullNotice, remove, clear }: Props) {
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
                      {name}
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
