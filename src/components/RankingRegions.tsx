import { useEffect, useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import type { CatalogUniversity, Locale } from "../lib/catalog-types";

const key = "unirank.recentRegions.v1";

const copy = {
  zh: ["大洲", "所有大洲", "国家 / 地区", "所有国家 / 地区", "最近选择", "全部地区"],
  en: ["Continent", "All continents", "Country / region", "All countries / regions", "Recent selections", "All regions"],
  ja: ["大陸", "すべての大陸", "国・地域", "すべての国・地域", "最近の選択", "全地域"],
};
const continents: Record<string, [string, string]> = {
  Asia: ["亚洲", "アジア"], Europe: ["欧洲", "ヨーロッパ"], Africa: ["非洲", "アフリカ"],
  Americas: ["美洲", "南北アメリカ"], "North America": ["北美洲", "北アメリカ"],
  "South America": ["南美洲", "南アメリカ"], Oceania: ["大洋洲", "オセアニア"],
  Antarctica: ["南极洲", "南極"],
};

function validRecent(value: unknown, codes: Set<string>) {
  if (!Array.isArray(value)) return [];
  const result = new Set<string>();
  for (const item of value) {
    if (typeof item === "string" && codes.has(item)) result.add(item);
    if (result.size === 3) break;
  }
  return [...result];
}

interface Props {
  data: CatalogUniversity[];
  locale: Locale | "ja";
  regions: Intl.DisplayNames;
  ready: boolean;
  continent: string;
  country: string;
  onChange: (continent: string, country: string) => void;
}

export default function RankingRegions({ data, locale, regions, ready, continent, country, onChange }: Props) {
  const [area, allAreas, region, allRegions, last, compact] = copy[locale];
  const [recent, setRecent] = useState<string[]>([]);
  // Native arrow stepping changes a closed select one item at a time. Keep
  // its cursor in the alphabetical list instead of jumping to a new shortcut.
  const [stepping, setStepping] = useState(false);
  const codes = useMemo(
    () => new Set(data.flatMap(u => u.countryCode ? [u.countryCode] : [])),
    [data],
  );
  const choices = useMemo(() => {
    const areas = new Set<string>();
    const available = new Set<string>();
    for (const u of data) {
      if (u.continent) areas.add(u.continent);
      if (!u.countryCode) continue;
      if (!continent || u.continent === continent) available.add(u.countryCode);
    }
    const sorted = [...available].sort((a, b) =>
      (regions.of(a) || a).localeCompare(regions.of(b) || b, locale),
    );
    return { areas: [...areas].sort(), sorted, available };
  }, [data, continent, regions, locale]);

  useEffect(() => {
    if (!ready) return;
    try {
      setRecent(validRecent(JSON.parse(localStorage.getItem(key) || "[]"), codes));
    } catch {
      // If storage is unavailable, keep the in-memory history.
    }
  }, [ready, codes]);

  const shortcuts = recent.filter(code => choices.available.has(code));
  const selected = !stepping && shortcuts.includes(country) ? "recent:" + country : country;
  const areaName = (id: string) => locale === "en" ? id : continents[id]?.[locale === "zh" ? 0 : 1] || id;
  function select(code: string) {
    if (code && !choices.available.has(code)) return;
    if (code) {
      const next = validRecent([code, ...recent], codes);
      setRecent(next);
      try {
        localStorage.setItem(key, JSON.stringify(next));
      } catch {
        // A private or full store must not block filtering.
      }
    }
    onChange(continent, code);
  }

  const options = choices.sorted.map(code => <option key={code} value={code}>{regions.of(code)}</option>);
  return (
    <>
      <label>
        <span className="sr-only">{area}</span>
        <span className="ranking-choice">
          <select disabled={!ready} value={continent} onChange={e => onChange(e.target.value, "")}>
            <option value="">{allAreas}</option>
            {choices.areas.map(id => <option key={id} value={id}>{areaName(id)}</option>)}
          </select>
          <span aria-hidden="true">{continent ? areaName(continent) : allAreas}<ChevronDown size={16} /></span>
        </span>
      </label>
      <label>
        <span className="sr-only">{region}</span>
        <span className="ranking-choice">
          <select
            disabled={!ready}
            value={selected}
            onKeyDown={e => {
              if (!CSS.supports("appearance: base-select")) setStepping(e.key.startsWith("Arrow"));
            }}
            onBlur={() => setStepping(false)}
            onPointerDown={() => setStepping(false)}
            onChange={e => select(e.target.value.replace(/^recent:/, ""))}
          >
            <option value="">{allRegions}</option>
            {shortcuts.length ? (
              <>
                <optgroup label={last}>
                  {shortcuts.map(code => <option key={code} value={"recent:" + code}>{regions.of(code)}</option>)}
                </optgroup>
                <optgroup label={allRegions}>{options}</optgroup>
              </>
            ) : options}
          </select>
          <span aria-hidden="true">{country ? regions.of(country) : (
            <span><span className="region-long">{allRegions}</span><span className="region-short">{compact}</span></span>
          )}<ChevronDown size={16} /></span>
        </span>
      </label>
    </>
  );
}
