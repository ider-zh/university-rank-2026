import { useDeferredValue, useEffect, useMemo, useState } from "react";
import {
  useReactTable,
  getCoreRowModel,
  getSortedRowModel,
  getPaginationRowModel,
  type ColumnDef,
  type SortingState,
} from "@tanstack/react-table";
import {
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  Search,
} from "lucide-react";
import { Slider } from "./ui/Slider";
import { Checkbox } from "./ui/Checkbox";
import { admissionSchools, profilePath } from "../lib/gaokao-schools";
import { localizedName } from "../lib/locale-routing.mjs";
import SchoolLogo from "./SchoolLogo";
import SubjectPicker from "./SubjectPicker";
import RankingTable, { MobileSort, type Ranked } from "./RankingTable";
import RankingComparison from "./RankingComparison";
import { COMPARISON_LIMIT, points } from "../lib/ranking-display";
import {
  DEFAULT_WEIGHTS,
  rankUniversities,
  filterUniversities,
} from "../lib/ranking.mjs";
import {
  METRICS,
  metricLabels,
  type Locale,
  type CatalogUniversity,
  type Featured,
  type Subject,
  type SubjectData,
  type Metric,
} from "../lib/catalog-types";

interface Props {
  locale: Locale | "ja";
  url: string;
  release: string;
  count: number;
  excludedCount: number;
  initial: CatalogUniversity[];
  featured: Featured[];
  logos: Record<string, string>;
  subjects: Subject[];
}
const control =
  "ranking-control border border-line bg-white px-3 py-2 text-sm text-ink";

export default function Rankings({
  locale,
  url,
  release,
  count,
  initial,
  featured,
  logos,
  subjects,
}: Props) {
  const ja = locale === "ja";
  const zh = locale === "zh";
  const [data, setData] = useState(initial);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState("");
  const query = useDeferredValue(search);
  const [admissions, setAdmissions] = useState<Record<string,string>>();
  useEffect(() => {
    const initialName = new URLSearchParams(location.search).get("university");
    if (initialName) setSearch(initialName);
  }, []);
  useEffect(() => {
    if (zh && query.trim() && !admissions) admissionSchools().then(setAdmissions).catch(() => {});
  }, [query, admissions, zh]);
  const matches = useMemo(() => {
    const text = query.trim().replaceAll("(", "（").replaceAll(")", "）");
    return !text || !admissions ? [] : Object.entries(admissions).filter(([code, name]) =>
      name.includes(text) || code === text
    ).sort((a, b) => a[1].length - b[1].length).slice(0, 12);
  }, [query, admissions]);
  const [country, setCountry] = useState("");
  const [continent, setContinent] = useState("");
  const [weights, setWeights] = useState({ ...DEFAULT_WEIGHTS });
  const [enabled, setEnabled] = useState<Record<Metric, boolean>>({
    reputation: true,
    academic: true,
    financial: true,
    faculty: true,
    alumnus: true,
  });
  const [custom, setCustom] = useState(false);
  const [subject, setSubject] = useState("");
  const [subjectData, setSubjectData] = useState<SubjectData | null>(null);
  const [subjectError, setSubjectError] = useState("");
  const [subjectAttempt, setSubjectAttempt] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [fullNotice, setFullNotice] = useState(false);
  const [sorting, setSorting] = useState<SortingState>([]);
  const [pagination, setPagination] = useState({ pageIndex: 0, pageSize: 20 });
  const regions = useMemo(
    () => new Intl.DisplayNames([locale], { type: "region" }),
    [locale],
  );
  const names = metricLabels[locale];
  const activeWeights = useMemo(
    () =>
      Object.fromEntries(
        METRICS.map((key) => [key, enabled[key] ? weights[key] : 0]),
      ),
    [enabled, weights],
  );
  const weightSum = Object.values(activeWeights).reduce((n, v) => n + v, 0);
  const invalid = custom && !subject && weightSum === 0;
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    fetch(url, { signal: controller.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        return r.json();
      })
      .then((value) => {
        if (
          value.release !== release ||
          !Array.isArray(value.universities) ||
          value.universities.length !== count
        )
          throw new Error();
        if (controller.signal.aborted) return;
        setData(value.universities);
        setReady(true);
      })
      .catch((error) => {
        if (!controller.signal.aborted && error.name !== "AbortError")
          setError(
            ja ? "ランキングを読み込めませんでした。もう一度お試しください。" : zh
              ? "完整榜单加载失败，请重试。"
              : "Unable to load the complete ranking. Please retry.",
          );
      });
    return () => controller.abort();
  }, [url, release, count, attempt, zh, ja]);
  useEffect(() => {
    setSubjectData(null);
    setSubjectError("");
    const target = subjects.find((s) => s.id === subject);
    if (!target) return;
    const controller = new AbortController();
    fetch(target.url, { signal: controller.signal })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        return r.json();
      })
      .then((value) => {
        if (
          value.release !== release ||
          value.source !== "legacy-2025" ||
          value.name !== target.name ||
          !Array.isArray(value.rows) || value.rows.length !== target.count
        )
          throw new Error();
        if (!controller.signal.aborted) setSubjectData(value);
      })
      .catch((error) => {
        if (!controller.signal.aborted && error.name !== "AbortError")
          setSubjectError(
            zh ? "学科榜加载失败。" : ja ? "分野別ランキングを読み込めませんでした。" : "Unable to load subject rankings.",
          );
      });
    return () => controller.abort();
  }, [subject, subjects, release, zh, ja, subjectAttempt]);
  const ranked: Ranked[] = useMemo(() => {
    if (invalid) return [];
    if (subject) {
      if (!subjectData) return [];
      const map = new Map(data.map((u) => [u.id, u]));
      return subjectData.rows.flatMap((r) => {
        const u = map.get(r.id);
        return u ? [{ ...u, rank: r.rank, score: r.score }] : [];
      });
    }
    return rankUniversities(data, custom ? activeWeights : null);
  }, [data, activeWeights, custom, invalid, subject, subjectData]);
  const filtered = useMemo(
    () => filterUniversities(ranked, { query, country, continent }),
    [ranked, query, country, continent],
  );
  const countryOptions = useMemo(
    () =>
      [
        ...new Set(
          data.map((u) => u.countryCode).filter((x): x is string => Boolean(x)),
        ),
      ].sort((a, b) =>
        (regions.of(a) || a).localeCompare(regions.of(b) || b, locale),
      ),
    [data, regions, locale],
  );
  const continentOptions = useMemo(
    () =>
      [
        ...new Set(
          data.map((u) => u.continent).filter((x): x is string => Boolean(x)),
        ),
      ].sort(),
    [data],
  );
  const continentNames: Record<string, string> = {
    Asia: "亚洲",
    Europe: "欧洲",
    Africa: "非洲",
    Americas: "美洲",
    "North America": "北美洲",
    "South America": "南美洲",
    Oceania: "大洋洲",
    Antarctica: "南极洲",
  };
  const continentNamesJa: Record<string, string> = {
    Asia: "アジア", Europe: "ヨーロッパ", Africa: "アフリカ", Americas: "南北アメリカ",
    "North America": "北アメリカ", "South America": "南アメリカ", Oceania: "オセアニア", Antarctica: "南極",
  };
  function firstPage() {
    setPagination((p) => ({ ...p, pageIndex: 0 }));
  }
  function selectSubject(id: string) {
    setSubjectData(null);
    setSubjectError("");
    setSubject(id);
    setSorting([]);
    firstPage();
  }
  function choose(id: string, checked: boolean) {
    if (checked && selected.length >= COMPARISON_LIMIT) {
      setFullNotice(true);
      return;
    }
    setFullNotice(false);
    setSelected(ids => checked ? [...new Set([...ids, id])] : ids.filter(x => x !== id));
  }
  function clearComparison() {
    setSelected([]);
    setFullNotice(false);
    const target = document.querySelector<HTMLElement>('.ranking-entry [aria-checked="true"]')
      || document.querySelector<HTMLElement>(".ranking-table");
    target?.focus();
  }
  function removeSchool(id: string) {
    if (selected.length === 1) clearComparison();
    else choose(id, false);
  }
  const columns = useMemo<ColumnDef<Ranked>[]>(
    () => [
      {
        id: "compare",
        header: () => (
          <span className="sr-only">
            {zh ? "选择对比" : ja ? "比較する大学を選択" : "Select to compare"}
          </span>
        ),
        enableSorting: false,
      },
      {
        accessorKey: "rank",
        header: ja ? (subject ? "分野別順位" : custom ? "カスタム順位" : "サイト順位") : zh
          ? subject
            ? "学科名次"
            : custom
              ? "自定义名次"
              : "本站名次"
          : subject
            ? "Subject rank"
            : custom
              ? "Custom rank"
              : "Site rank",
        cell: ({ getValue }) => (
          <span className="font-semibold tabular-nums">
            {getValue<number>().toLocaleString(locale)}
          </span>
        ),
      },
      {
        id: "name",
        accessorFn: (u) => localizedName(u.names, locale),
        header: zh ? "大学" : ja ? "大学" : "University",
        cell: ({ row }) => {
          const u = row.original;
          const f = featured.find((x) => x.id === u.id);
          return (
            <a
              className="ranking-school hover:underline"
              href={
                f
                  ? `/${locale}/university/${u.id}/`
                  : `/${locale}/university/?id=${u.id}`
              }
            >
              <SchoolLogo
                url={logos[u.id]}
                name={localizedName(u.names, locale)}
                locale={locale}
                decorative
                list
              />
              <span>
                <span className="block font-medium">{localizedName(u.names, locale)}</span>
                {zh && u.names.zh !== u.names.en && (
                  <span lang="en" className="ranking-secondary-name mt-1 block text-xs text-muted">
                    {u.names.en}
                  </span>
                )}
              </span>
            </a>
          );
        },
      },
      {
        id: "country",
        accessorFn: (u) => (u.countryCode ? regions.of(u.countryCode) : ""),
        header: zh ? "国家 / 地区" : ja ? "国・地域" : "Country / region",
        cell: ({ getValue }) => (
          <span className="whitespace-nowrap text-muted">
            {getValue<string>() || "—"}
          </span>
        ),
      },
      {
        accessorKey: "score",
        header: subject ? (zh ? "学科得分" : ja ? "分野別得点" : "Subject score")
          : zh ? "综合分" : ja ? "総合得点" : "Score",
        cell: ({ getValue }) => (
          <span className="font-semibold tabular-nums">
            {Number.isFinite(getValue()) ? getValue<number>().toFixed(2) : "—"}
          </span>
        ),
      },
      ...(!subject
        ? METRICS.map((key) => ({
            id: key,
            accessorFn: (u: Ranked) => points(u.metrics?.[key]),
            sortUndefined: "last" as const,
            header: names[key],
            cell: ({ getValue }: { getValue: () => unknown }) => (
              <span className="tabular-nums text-muted">
                {Number.isFinite(getValue()) ? Number(getValue()).toFixed(2) : "—"}
              </span>
            ),
          }))
        : []),
    ],
    [locale, zh, ja, custom, subject, featured, logos, regions, names],
  );
  const table = useReactTable({
    data: filtered,
    getRowId: (u) => u.id,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    state: { sorting, pagination },
    onSortingChange: (next) => {
      setSorting(next);
      firstPage();
    },
    onPaginationChange: setPagination,
    autoResetPageIndex: false,
  });
  const compared = useMemo(
    () =>
      selected.flatMap((id) => {
        const u = data.find((u) => u.id === id);
        return u ? [u] : [];
      }),
    [selected, data],
  );
  function reset() {
    setSearch("");
    setCountry("");
    setContinent("");
    setSubject("");
    setWeights({ ...DEFAULT_WEIGHTS });
    setEnabled({
      reputation: true,
      academic: true,
      financial: true,
      faculty: true,
      alumnus: true,
    });
    setCustom(false);
    setSorting([]);
    setSelected([]);
    setFullNotice(false);
    firstPage();
  }
  const busy = (!ready && !error) || Boolean(subject && !subjectData && !subjectError);
  return (
    <section id="rankings" className="rankings-section scroll-mt-6 py-10">
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="mb-2 text-xs tracking-widest text-muted uppercase">
            {zh ? "01 / 榜单索引" : ja ? "01 / 大学ランキング" : "01 / THE RANKINGS"}
          </p>
          <h2 className="display text-3xl font-semibold">
            {zh ? "世界大学排名" : ja ? "世界大学ランキング" : "World university rankings"}
          </h2>
        </div>
        <button
          type="button"
          className={`${control} flex items-center gap-2`}
          onClick={reset}
        >
          <RotateCcw size={14} />
          {zh ? "重置" : ja ? "リセット" : "Reset"}
        </button>
      </div>
      <p className="mb-6 text-sm leading-7 text-muted">
        {zh
          ? `探索本站收录的 ${count.toLocaleString("zh")} 所大学，按你关注的维度调整权重，比较院校特色。排名在全部收录院校中计算，地区与名称筛选帮助你聚焦感兴趣的学校。`
          : ja ? `世界の${count.toLocaleString("ja")}大学を比較できます。評価指標の重みを調整したり、国・地域や大学名で絞り込んだりできます。順位は全大学を対象に算出します。`
          : `Explore the ${count.toLocaleString("en")} universities in our collection. Adjust the weights to reflect your priorities and compare institutions. Ranks are calculated across the full collection; region and name filters help you focus on schools of interest.`}
      </p>
      <div className="ranking-filters mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="relative">
          <span className="sr-only">
            {zh ? "搜索大学" : ja ? "大学を検索" : "Search universities"}
          </span>
          <Search size={16} className="absolute top-3 left-3 text-muted" />
          <input
            disabled={!ready}
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              firstPage();
            }}
            className={`${control} w-full pl-9`}
            placeholder={zh ? "校名或校区 / English" : ja ? "大学名" : "University or campus"}
          />
        </label>
        <label>
          <span className="sr-only">{zh ? "大洲" : ja ? "大陸" : "Continent"}</span>
          <select
            disabled={!ready}
            value={continent}
            onChange={(e) => {
              setContinent(e.target.value);
              setCountry("");
              firstPage();
            }}
            className={`${control} w-full`}
          >
            <option value="">{zh ? "所有大洲" : ja ? "すべての大陸" : "All continents"}</option>
            {continentOptions.map((c) => (
              <option key={c} value={c}>
                {zh ? continentNames[c] || c : ja ? continentNamesJa[c] || c : c}
              </option>
            ))}
          </select>
        </label>
        <label>
          <span className="sr-only">
            {zh ? "国家 / 地区" : ja ? "国・地域" : "Country / region"}
          </span>
          <select
            disabled={!ready}
            value={country}
            onChange={(e) => {
              setCountry(e.target.value);
              firstPage();
            }}
            className={`${control} w-full`}
          >
            <option value="">
              {zh ? "所有国家 / 地区" : ja ? "すべての国・地域" : "All countries / regions"}
            </option>
            {countryOptions.map((c) => (
              <option key={c} value={c}>
                {regions.of(c)}
              </option>
            ))}
          </select>
        </label>
        <SubjectPicker locale={locale} subjects={subjects} selected={subject} ready={ready} onSelect={selectSubject} />
      </div>
      {zh && !!matches.length && <aside className="mb-5 border-l-2 border-accent bg-white px-4 py-3 text-sm">
        <h3 className="mb-2 font-semibold">{zh ? "高考招生院校与校区" : "Gaokao universities and campuses"}</h3>
        <ul className="flex flex-wrap gap-x-6 gap-y-2">
          {matches.map(([code, title]) => <li key={code}>
            <a lang="zh" className="text-accent hover:underline"
              href={profilePath(locale, code, new URLSearchParams(location.search))}>{title} ↗</a>
          </li>)}
        </ul>
      </aside>}
      <details
        className="weight-panel mb-5 border-y border-line p-5"
      >
        <summary className="font-medium">
          {zh ? "自定义五维权重" : ja ? "評価指標の重みを調整" : "Customize your weights"}{" "}
          <span className="ml-2 text-xs font-normal text-muted">
            {subject
              ? zh
                ? "综合榜专用"
                : ja ? "総合ランキング用" : "Overall ranking only"
              : custom
                ? zh
                  ? "自定义模式"
                  : ja ? "カスタム" : "Custom mode"
                : zh
                  ? "默认权重"
                  : ja ? "標準の重み" : "Default weights"}
          </span>
        </summary>
        {subject ? (
          <p className="mt-3 text-sm text-muted">
            {zh
              ? "学科榜展示 2025 年该学科前 2,000 名中本站收录的大学。切回综合排名可调整五维权重。"
              : ja ? "分野別ランキングは、2025年の各分野上位2,000校のうち当サイトに掲載する大学を表示します。総合ランキングで指標の重みを調整できます。"
              : "Subject rankings show universities in our collection among the top 2,000 in each field in 2025. Switch to the overall ranking to adjust weights."}
          </p>
        ) : (
          <div className="mt-5 grid gap-6 sm:grid-cols-2 lg:grid-cols-5">
            {METRICS.map((key) => (
              <div key={key}>
                <div className="mb-3 flex items-center justify-between gap-2">
                  <label className="flex items-center gap-2 text-sm">
                    <Checkbox
                      checked={enabled[key]}
                      disabled={!ready}
                      aria-label={`${zh ? "启用" : ja ? "有効にする" : "Enable"} ${names[key]}`}
                      onCheckedChange={(v) => {
                        setEnabled((x) => ({ ...x, [key]: v === true }));
                        setCustom(true);
                        firstPage();
                      }}
                    />
                    {names[key]}
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    aria-label={`${names[key]} ${zh ? "权重" : ja ? "重み" : "weight"}`}
                    disabled={!ready || !enabled[key]}
                    value={weights[key]}
                    className="w-14 rounded border border-line bg-white px-1 py-1 text-right text-xs tabular-nums"
                    onChange={(e) => {
                      setWeights((w) => ({
                        ...w,
                        [key]: Math.max(
                          0,
                          Math.min(100, Number(e.target.value) || 0),
                        ),
                      }));
                      setCustom(true);
                      firstPage();
                    }}
                  />
                </div>
                <Slider
                  min={0}
                  max={100}
                  step={1}
                  value={[weights[key]]}
                  disabled={!ready || !enabled[key]}
                  aria-label={`${names[key]} ${zh ? "权重滑块" : ja ? "重みの調整" : "weight slider"}`}
                  onValueChange={([v]) => {
                    setWeights((w) => ({ ...w, [key]: v }));
                    setCustom(true);
                    firstPage();
                  }}
                />
                <p className="mt-1 text-right text-xs text-muted">
                  {weightSum
                    ? ((activeWeights[key] / weightSum) * 100).toFixed(1)
                    : "0.0"}
                  %
                </p>
              </div>
            ))}
          </div>
        )}
      </details>
      <div className="ranking-results">
        <div role="status" aria-live="polite" className="text-sm text-muted">
          {busy
            ? zh ? "正在加载榜单…" : ja ? "ランキングを読み込み中…" : "Loading rankings…"
            : error || subjectError ||
              (zh ? `找到 ${filtered.length.toLocaleString("zh")} 所大学`
                : ja ? `${filtered.length.toLocaleString("ja")}大学`
                : `${filtered.length.toLocaleString("en")} universities found`)}
          {subject && !busy && !subjectError && <span className="ranking-year"> · 2025</span>}
        </div>
        <MobileSort table={table} locale={locale} />
      </div>
      {error && (
        <button className={control} onClick={() => setAttempt((a) => a + 1)}>
          {zh ? "重新加载" : ja ? "再試行" : "Retry"}
        </button>
      )}
      {subjectError && (
        <button
          className={control}
          onClick={() => setSubjectAttempt((a) => a + 1)}
        >
          {zh ? "重新加载学科榜" : ja ? "分野別ランキングを再読み込み" : "Retry subject"}
        </button>
      )}
      {invalid && (
        <p
          role="alert"
          className="mb-4 rounded bg-amber-50 p-3 text-sm text-amber-900"
        >
          {zh
            ? "请至少启用一项大于 0 的权重。"
            : ja ? "1つ以上の指標に正の重みを設定してください。" : "Enable at least one positive weight."}
        </p>
      )}
      <RankingTable table={table} locale={locale} selected={selected} choose={choose} />
      {!busy && !error && !subjectError && !invalid && filtered.length === 0 && (
        <p className="p-10 text-center text-muted">
          {zh ? "请调整筛选条件，查找匹配的大学。"
            : ja ? "条件を変更して大学を検索してください。"
            : "Try different filters to find universities."}
        </p>
      )}
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-sm">
        <label className="flex items-center gap-2 text-muted">
          {zh ? "每页" : ja ? "表示件数" : "Rows per page"}
          <select
            aria-label={zh ? "每页条数" : ja ? "表示件数" : "Rows per page"}
            className={control}
            value={pagination.pageSize}
            onChange={(e) =>
              setPagination({ pageIndex: 0, pageSize: Number(e.target.value) })
            }
          >
            {[20, 50, 100].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </label>
        <div className="flex items-center gap-4">
          <button
            aria-label={zh ? "上一页" : ja ? "前のページ" : "Previous page"}
            className={`${control} disabled:opacity-30`}
            onClick={() => table.previousPage()}
            disabled={busy || !table.getCanPreviousPage()}
          >
            <ChevronLeft size={16} />
          </button>
          <span className="tabular-nums">
            {filtered.length ? pagination.pageIndex + 1 : 0} /{" "}
            {table.getPageCount()}
          </span>
          <button
            aria-label={zh ? "下一页" : ja ? "次のページ" : "Next page"}
            className={`${control} disabled:opacity-30`}
            onClick={() => table.nextPage()}
            disabled={busy || !table.getCanNextPage()}
          >
            <ChevronRight size={16} />
          </button>
        </div>
      </div>
      <RankingComparison locale={locale} schools={compared} logos={logos} fullNotice={fullNotice}
        remove={removeSchool} clear={clearComparison} />
    </section>
  );
}
