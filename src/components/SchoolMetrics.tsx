import { ChartColumn } from 'lucide-react';
import { METRICS, metricLabels, type CatalogUniversity, type Locale } from '../lib/catalog-types';

const copy = {
  zh: ['五维表现', '本站名次', '综合分'],
  en: ['Academic profile', 'Site rank', 'Score'],
  ja: ['五つの指標', 'サイト順位', '総合スコア'],
};

function points(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1
    ? value * 100 : undefined;
}

export default function SchoolMetrics({ university, locale, rank }: {
  university: Pick<CatalogUniversity, 'sourceScore' | 'metrics'>;
  locale: Locale | 'ja';
  rank?: number;
}) {
  const [title, rankName, scoreName] = copy[locale];
  const total = points(university.sourceScore);
  const bars = METRICS.flatMap(key => {
    const value = points(university.metrics?.[key]);
    return value === undefined ? [] : [{ key, value }];
  });
  if (!bars.length && total === undefined && rank === undefined) return null;
  return (
    <section id="metrics" data-school-section={title} className="border-t border-line py-9">
      <div className="mb-7 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold"><ChartColumn className="school-icon" aria-hidden="true" />{title}</h2>
        {(rank !== undefined || total !== undefined) && <p className="text-xs text-muted">
          {rank !== undefined && <span>{rankName} {rank}</span>}
          {rank !== undefined && total !== undefined && ' · '}
          {total !== undefined && <span>{scoreName} {total.toFixed(2)} / 100</span>}
        </p>}
      </div>
      {!!bars.length && <dl className="grid grid-cols-2 gap-4 md:grid-cols-5">
        {bars.map(({key, value}) => (
          <div key={key} className="min-w-0 rounded-lg border border-line bg-white/60 px-4 py-6 sm:px-5">
            <dt className="text-xs text-muted">{metricLabels[locale][key]}</dt>
            <dd className="display mt-3 text-3xl tabular-nums">
              {value.toFixed(2)}<span className="sr-only"> / 100</span>
              <div aria-hidden="true" className="mt-4 h-1 overflow-hidden rounded-full bg-line">
                <div className="h-full bg-ink/70" style={{width: value + '%'}} />
              </div>
            </dd>
          </div>
        ))}
      </dl>}
    </section>
  );
}
