import { useId, useState, type ChangeEvent } from "react";
import { flexRender, type Row, type Table } from "@tanstack/react-table";
import { ArrowDown, ArrowDownUp, ArrowUp, ChevronDown } from "lucide-react";
import { Checkbox } from "./ui/Checkbox";
import { localizedName } from "../lib/locale-routing.mjs";
import { points } from "../lib/ranking-display";
import { METRICS, metricLabels, type CatalogUniversity, type Locale } from "../lib/catalog-types";

export type Ranked = CatalogUniversity & { rank: number; score: number };
type Language = Locale | "ja";
type TableProps = {
  table: Table<Ranked>;
  locale: Language;
  selected: string[];
  choose: (id: string, checked: boolean) => void;
};

const labels = {
  zh: {
    title: "大学排名表",
    compare: "对比",
    details: "地区与五维",
    metrics: "综合榜五维",
    rank: "名次",
    score: "得分",
    sort: "排序",
    initial: "默认顺序",
  },
  en: {
    title: "University rankings",
    compare: "Compare",
    details: "Region and metrics",
    metrics: "Overall metrics",
    rank: "Rank",
    score: "Score",
    sort: "Sort by",
    initial: "Default order",
  },
  ja: {
    title: "大学ランキング",
    compare: "比較",
    details: "地域と評価指標",
    metrics: "総合評価の指標",
    rank: "順位",
    score: "得点",
    sort: "並べ替え",
    initial: "標準順",
  },
};

// The narrow layout hides the secondary columns, but all column sorts stay available.
export function MobileSort({ table, locale }: Pick<TableProps, "table" | "locale">) {
  const text = labels[locale];
  const sort = table.getState().sorting[0];
  function change(event: ChangeEvent<HTMLSelectElement>) {
    const [id, order] = event.target.value.split("/");
    table.setSorting(id ? [{ id, desc: order === "desc" }] : []);
  }
  return (
    <label className="ranking-sort">
      <span>{text.sort}</span>
      <select onChange={change} value={sort ? sort.id + (sort.desc ? "/desc" : "/asc") : ""}>
        <option value="">{text.initial}</option>
        {table
          .getVisibleLeafColumns()
          .filter((col) => col.getCanSort())
          .map((col) => (
            <optgroup key={col.id} label={String(col.columnDef.header)}>
              <option value={col.id + "/asc"}>{String(col.columnDef.header)} ↑</option>
              <option value={col.id + "/desc"}>{String(col.columnDef.header)} ↓</option>
            </optgroup>
          ))}
      </select>
    </label>
  );
}

function RankingRow({
  row,
  locale,
  choose,
  checked,
}: {
  row: Row<Ranked>;
  locale: Language;
  choose: TableProps["choose"];
  checked: boolean;
}) {
  const [open, setOpen] = useState(false);
  const detailsId = useId();
  const text = labels[locale];
  const school = row.original;
  const name = localizedName(school.names, locale);
  const cells = row.getVisibleCells();
  const country = row.getValue<string>("country");
  const metrics = open
    ? METRICS.flatMap((key) => {
        const score = points(school.metrics?.[key]);
        return score === undefined ? [] : [{ key, score }];
      })
    : [];
  function toggle() {
    setOpen((previous) => !previous);
  }
  function select(checked: boolean | "indeterminate") {
    choose(school.id, checked === true);
  }
  return (
    <>
      <tr className="ranking-entry" data-selected={checked || undefined}>
        {cells.map((cell) => (
          <td key={cell.id} data-col={cell.column.id}>
            {cell.column.id === "compare" ? (
              <Checkbox aria-label={text.compare + " " + name} checked={checked} onCheckedChange={select} />
            ) : (
              flexRender(cell.column.columnDef.cell, cell.getContext())
            )}
          </td>
        ))}
        <td className="ranking-expand">
          <button
            type="button"
            aria-expanded={open}
            onClick={toggle}
            aria-controls={open ? detailsId : undefined}
            aria-label={name + " · " + text.details}
          >
            <ChevronDown size={17} aria-hidden="true" />
          </button>
        </td>
      </tr>
      {open && (
        <tr className="ranking-details">
          {/* Only the five visible columns belong to the narrow table layout. */}
          <td colSpan={5} id={detailsId}>
            <div className="ranking-region">
              {country && <strong>{country}</strong>}
              {locale === "zh" && name !== school.names.en && <span lang="en">{school.names.en}</span>}
            </div>
            {metrics.length > 0 && (
              <>
                <p>{text.metrics}</p>
                <dl>
                  {metrics.map(({ key, score }) => (
                    <div key={key}>
                      <dt>{metricLabels[locale][key]}</dt>
                      <dd>
                        {score.toFixed(2)}
                        <span aria-hidden="true" className="ranking-scale">
                          <span style={{ width: Math.min(100, Math.max(0, score)) + "%" }} />
                        </span>
                      </dd>
                    </div>
                  ))}
                </dl>
              </>
            )}
          </td>
        </tr>
      )}
    </>
  );
}

export default function RankingTable({ table, locale, selected, choose }: TableProps) {
  const text = labels[locale];
  return (
    <div
      className="ranking-table overflow-x-auto border-y border-line bg-surface"
      role="region"
      tabIndex={0}
      aria-label={text.title}
    >
      <table className="w-full text-left text-sm">
        <thead>
          <tr>
            {table.getHeaderGroups()[0].headers.map(({ id, column, getContext }) => {
              const sort = column.getIsSorted();
              const Icon = sort === "asc" ? ArrowUp : sort === "desc" ? ArrowDown : ArrowDownUp;
              const short = id === "rank" || id === "score" ? text[id] : null;
              const title = flexRender(column.columnDef.header, getContext());
              return (
                <th
                  key={id}
                  scope="col"
                  data-col={id}
                  aria-sort={sort === "asc" ? "ascending" : sort === "desc" ? "descending" : undefined}
                >
                  {column.getCanSort() ? (
                    <button type="button" onClick={column.getToggleSortingHandler()}>
                      {short ? (
                        <>
                          <span className="long-label">{title}</span>
                          <span className="short-label">{short}</span>
                        </>
                      ) : (
                        title
                      )}
                      <Icon size={12} aria-hidden="true" />
                    </button>
                  ) : (
                    title
                  )}
                </th>
              );
            })}
            <th scope="col" className="ranking-expand">
              <span className="sr-only">{text.details}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <RankingRow
              key={row.original.id}
              row={row}
              locale={locale}
              checked={selected.includes(row.original.id)}
              choose={choose}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}
