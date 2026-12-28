import { useEffect, useRef } from "react";
import type { PaginationState, SortingState } from "@tanstack/react-table";
import { METRICS, type CatalogUniversity, type Metric, type Subject, type Weights } from "../lib/catalog-types";
import { markRankingVisit } from "../lib/ranking-return";
import { comparisonIds, normalClick } from "../lib/ranking-links";

interface Filters {
  search: string;
  country: string;
  continent: string;
  subject: string;
  weights: Weights;
  enabled: Record<Metric, boolean>;
  custom: boolean;
  sorting: SortingState;
  pagination: PaginationState;
}

interface Position {
  y: number;
  left: number;
  weightsOpen: boolean;
  link?: { href: string; comparison: boolean; top: number };
}

interface Snapshot extends Filters, Position {
  version: string;
  selected: string[];
}

function valid(state: Snapshot | undefined, version: string, subjects: Subject[]): state is Snapshot {
  if (!state || state.version !== version) return false;
  const { pageIndex, pageSize } = state.pagination ?? {};
  return [state.search, state.country, state.continent, state.subject].every(s => typeof s === "string") &&
    (!state.country || /^[A-Z]{2}$/.test(state.country)) &&
    (!state.subject || subjects.some(s => s.id === state.subject)) &&
    typeof state.custom === "boolean" && METRICS.every(k =>
      Number.isFinite(state.weights?.[k]) && state.weights[k] >= 0 && state.weights[k] <= 100 &&
      typeof state.enabled?.[k] === "boolean") &&
    Array.isArray(state.sorting) && state.sorting.every(s =>
      s && ["rank", "name", "score", "country", ...METRICS].includes(s.id) && typeof s.desc === "boolean") &&
    Array.isArray(state.selected) && state.selected.every(s => typeof s === "string") &&
    Number.isInteger(pageIndex) && pageIndex >= 0 && [20, 50, 100].includes(pageSize) &&
    Number.isFinite(state.y) && Number.isFinite(state.left);
}

function remember(snapshot: Snapshot, url?: URL) {
  try {
    history.replaceState({ ...history.state, ranking: snapshot }, "", url);
    // replaceState also resets the Navigation API state in Chromium.
    if (snapshot.link) markRankingVisit(new URL(snapshot.link.href));
    if (url) window.dispatchEvent(new Event("unirank:locationchange"));
  } catch {
    // Navigation stays native even if history writes are blocked.
  }
}

const schoolLinks = ".ranking-school, .compare-school";

function position(link?: HTMLAnchorElement): Position {
  return {
    y: window.scrollY,
    left: document.querySelector(".compare-scroll")?.scrollLeft ?? 0,
    weightsOpen: !!document.querySelector(".weight-panel[open]"),
    link: link && {
      href: link.href,
      comparison: link.classList.contains("compare-school"),
      top: link.getBoundingClientRect().top,
    },
  };
}

function returnToList(saved: Position) {
  const pane = document.querySelector(".compare-scroll");
  if (pane) pane.scrollLeft = saved.left;
  const active = saved.link;
  const target = active && Array.from(document.querySelectorAll<HTMLAnchorElement>(schoolLinks))
    .find(a => a.href === active.href && a.classList.contains("compare-school") === active.comparison);
  if (target) {
    target.focus({ preventScroll: true });
    markRankingVisit(target);
  }
  // Preserve the row's offset even if font loading or the viewport changed.
  const top = target && active && Number.isFinite(active.top)
    ? window.scrollY + target.getBoundingClientRect().top - active.top : saved.y;
  window.scrollTo({ top, behavior: "instant" });
}

interface Options {
  version: string;
  filters: Filters;
  subjects: Subject[];
  data: CatalogUniversity[];
  ready: boolean;
  settled: boolean;
  selected: string[];
  select: (ids: string[]) => void;
  restore: (filters: Filters) => void;
}

// Only the current history entry owns these filters. The public URL is a
// one-time selection input, never a serialization of the browsing session.
export default function useRankingHistory({
  version, filters, subjects, data, ready, settled, selected, select, restore,
}: Options) {
  const pending = useRef<{ saved?: Snapshot; incoming: string[] } | null>(null);
  const scroll = useRef<Snapshot | "comparison" | null>(null);
  const latest = useRef({ filters, selected });
  latest.current = { filters, selected };

  useEffect(() => {
    const params = new URLSearchParams(location.search);
    const saved = history.state?.ranking;
    const incoming = params.getAll("compare").flatMap(value => value.split(","));
    if (!incoming.length && valid(saved, version, subjects)) {
      restore(saved);
      pending.current = { saved, incoming: saved.selected };
      const details = document.querySelector<HTMLDetailsElement>(".weight-panel");
      if (details) details.open = !!saved.weightsOpen;
    } else {
      pending.current = { incoming };
      const name = params.get("university");
      if (name) restore({ ...latest.current.filters, search: name });
    }

    function save(link?: HTMLAnchorElement) {
      if (pending.current || scroll.current) return;
      const { filters, selected } = latest.current;
      remember({ ...filters, selected, version, ...position(link) });
    }
    let activated: HTMLAnchorElement | undefined;
    function click(event: MouseEvent) {
      if (!(event.target instanceof Element) || !normalClick(event)) return;
      activated = event.target.closest<HTMLAnchorElement>(schoolLinks) ?? undefined;
      if (activated && !activated.target) {
        window.clearTimeout(timer);
        save(activated);
      }
    }
    function savePosition(event?: Event) {
      if (event?.type === "toggle" && !(event.target instanceof HTMLDetailsElement)) return;
      const focused = document.activeElement;
      save(focused instanceof HTMLAnchorElement && focused.matches(schoolLinks) ? focused : undefined);
    }
    let timer: number;
    function onScroll() {
      window.clearTimeout(timer);
      timer = window.setTimeout(savePosition, 120);
    }
    function resume(event: PageTransitionEvent) {
      if (event.persisted && activated) {
        activated.focus({ preventScroll: true });
        activated = undefined;
      }
    }
    document.addEventListener("click", click);
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("popstate", savePosition);
    document.addEventListener("toggle", savePosition, true);
    window.addEventListener("pageshow", resume);
    return () => {
      document.removeEventListener("click", click);
      window.clearTimeout(timer);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("popstate", savePosition);
      document.removeEventListener("toggle", savePosition, true);
      window.removeEventListener("pageshow", resume);
    };
  }, [version]);

  useEffect(() => {
    if (!ready || !pending.current) return;
    const { saved, incoming } = pending.current;
    pending.current = null;
    const ids = comparisonIds(incoming, new Set(data.map(s => s.id)));
    if (incoming.length) select(ids);
    if (saved) scroll.current = { ...saved, selected: ids };
    else if (incoming.length) {
      const url = new URL(location.href);
      url.searchParams.delete("compare");
      if (!ids.length && url.hash === "#school-comparison") url.hash = "rankings";
      remember({ ...filters, selected: ids, version, ...position() }, url);
      if (ids.length) scroll.current = "comparison";
    }
  }, [ready, data]);

  // pagehide is too late to update the outgoing entry on a browser reload.
  // Commit changes here, including an empty selection after a shared link.
  const previousWeights = useRef(filters.weights);
  useEffect(() => {
    const adjustingWeight = previousWeights.current !== filters.weights;
    previousWeights.current = filters.weights;
    if (!ready || pending.current || scroll.current) return;
    let url: URL | undefined;
    if (!selected.length && location.hash === "#school-comparison") {
      url = new URL(location.href);
      url.hash = "";
    }
    const write = () => remember({ ...filters, selected, version, ...position() }, url);
    if (!adjustingWeight || !filters.custom) return write();
    // Avoid exhausting browser history rate limits while dragging a slider.
    const timer = window.setTimeout(write, 100);
    return () => window.clearTimeout(timer);
  }, [ready, filters, selected, version]);

  useEffect(() => {
    if (!ready || !settled || !scroll.current) return;
    const saved = scroll.current;
    // select(ids) commits in the next render. Do not consume the saved
    // position before the table (including any surviving columns) mounts.
    if (!selected.length && (saved === "comparison" || saved.selected.length)) return;
    const frame = requestAnimationFrame(() => {
      scroll.current = null;
      if (saved === "comparison") {
        const heading = document.getElementById("compare-title");
        heading?.focus({ preventScroll: true });
        heading?.scrollIntoView({ block: "start", behavior: "instant" });
        remember({ ...latest.current.filters, selected, version, ...position() });
      } else returnToList(saved);
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, settled, selected]);
}
