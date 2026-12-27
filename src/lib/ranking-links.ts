import { COMPARISON_LIMIT } from "./ranking-display";
import type { Locale } from "./catalog-types";

export function comparisonIds(values: string[], available: Set<string>) {
  const ids = new Set<string>();
  for (const value of values) {
    const id = value.trim();
    if (/^Q[1-9]\d*$/.test(id) && available.has(id)) ids.add(id);
    if (ids.size === COMPARISON_LIMIT) break;
  }
  return [...ids];
}

export function comparisonLink(locale: Locale | "ja", ids: string[], origin: string) {
  // Build from the origin only. No query or fragment from the current tab.
  const base = new URL(origin);
  if (!["http:", "https:"].includes(base.protocol)) throw new Error("Expected an HTTP origin");
  const list = comparisonIds(ids, new Set(ids));
  return `${base.origin}/${locale}/?compare=${list.join(",")}#school-comparison`;
}

export function normalClick(event: MouseEvent) {
  return event.button === 0 && !event.defaultPrevented &&
    !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
}
