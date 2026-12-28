import { useEffect, useId, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import type { Table } from "@tanstack/react-table";
import type { Locale } from "../lib/catalog-types";
import type { Ranked } from "./RankingTable";

const labels = {
  zh: {
    title: "榜单分页", previous: "上一页", next: "下一页", jump: "前往", input: "页码",
    page: (n: number) => `第 ${n} 页`, range: (n: number) => `请输入 1 至 ${n} 的整数页码`,
  },
  ja: {
    title: "ランキングのページ", previous: "前のページ", next: "次のページ", jump: "移動", input: "ページ番号",
    page: (n: number) => `${n}ページ目`, range: (n: number) => `1〜${n}の整数を入力してください`,
  },
  en: {
    title: "Ranking pages", previous: "Previous page", next: "Next page", jump: "Go", input: "Page number",
    page: (n: number) => `Page ${n}`, range: (n: number) => `Enter a whole page number from 1 to ${n}`,
  },
};

interface Props {
  table: Table<Ranked>;
  locale: Locale | "ja";
  busy: boolean;
}

export default function RankingPagination({ table, locale, busy }: Props) {
  const text = labels[locale];
  const pagination = table.getState().pagination;
  const count = table.getPageCount();
  const current = count ? pagination.pageIndex + 1 : 0;
  const locked = busy || count < 2;
  const start = Math.max(1, Math.min(current - 2, count - 4));
  const pages = Array.from({ length: Math.min(count, 5) }, (_, i) => start + i);
  const [draft, setDraft] = useState<string>();
  const [invalid, setInvalid] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const messageId = useId();

  // firstPage also replaces pagination when a filter resets the same page.
  useEffect(() => {
    setDraft(undefined);
    setInvalid(false);
  }, [pagination, count]);

  function go(page: number) {
    if (locked) return;
    if (!Number.isInteger(page) || page < 1 || page > count) {
      setInvalid(true);
      input.current?.focus();
      input.current?.select();
      return;
    }
    setDraft(undefined);
    setInvalid(false);
    table.setPageIndex(page - 1);
    const list = input.current?.closest(".rankings-section")?.querySelector<HTMLElement>(".ranking-table");
    list?.focus({ preventScroll: true });
    list?.scrollIntoView({ block: "start", behavior: "instant" });
  }

  return (
    <nav className="ranking-pages" aria-label={text.title}>
      <div className="ranking-pages-row">
        <button type="button" aria-label={text.previous} disabled={locked || current <= 1} onClick={() => go(current - 1)}>
          <ChevronLeft size={17} aria-hidden="true" />
        </button>
        <div className="ranking-neighbors">
          {pages.map(page => (
            <button type="button" key={page} aria-label={text.page(page)} aria-current={page === current ? "page" : undefined}
              disabled={locked} onClick={() => go(page)}>{page}</button>
          ))}
        </div>
        <form onSubmit={event => {
          event.preventDefault();
          const value = input.current?.value.trim() || "";
          go(/^[0-9０-９]+$/.test(value) ? Number(value.normalize("NFKC")) : NaN);
        }}>
          <input ref={input} aria-label={text.input} aria-invalid={invalid}
            aria-describedby={invalid ? messageId : undefined} inputMode="numeric" enterKeyHint="go"
            autoComplete="off" value={draft ?? current} disabled={locked} onFocus={event => event.target.select()}
            onChange={event => { setDraft(event.target.value); setInvalid(false); }} />
          <span>/ {count}</span>
          <button type="submit" disabled={locked}>{text.jump}</button>
        </form>
        <button type="button" aria-label={text.next} disabled={locked || current >= count} onClick={() => go(current + 1)}>
          <ChevronRight size={17} aria-hidden="true" />
        </button>
      </div>
      <span className="sr-only" aria-live="polite">{current ? text.page(current) : ""}</span>
      {invalid && <p id={messageId} role="alert">{text.range(count)}</p>}
    </nav>
  );
}
