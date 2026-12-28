/** School profiles and rankings use the same 0–100 scale. A missing metric is not a zero. */
export function points(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1
    ? value * 100 : undefined;
}

/** Compare one dimension at a time, with at least two comparable schools. */
export function comparisonScores(values: unknown[]) {
  const scores = values.map(points);
  const valid = scores.filter((score): score is number => score !== undefined);
  const max = valid.length > 1 ? Math.max(...valid) : undefined;
  return scores.map(score => ({
    label: score?.toFixed(2),
    highest: score !== undefined && score === max,
  }));
}

export const COMPARISON_LIMIT = 4;
