import { identity } from './catalog.mjs';
import { collectNews } from './collect.mjs';
import {
  googleNewsRSSURL, parseGoogleNews, gdeltQuery, parseGDELT,
  dedupeArticles, departmentCandidate,
} from './aggregate.mjs';
import { aggregateFetchText } from './aggregate-fetch.mjs';
import { sources, secondary } from './sources.mjs';

export const PILOT = Object.freeze(['Q13371', 'Q49112', 'Q34433', 'Q35794', 'Q49108']);
const PILOT_QIDS = new Set(PILOT);

function knownDepartmentURLs(qid, stateRecord) {
  const profiles = [sources.get(qid), secondary.get(qid)].filter(Boolean);
  return [
    ...profiles.flatMap(profile => [profile.feed, profile.list]),
    stateRecord?.active?.url,
    stateRecord?.previous?.url,
  ].filter(Boolean);
}

/**
 * Collect one school from all available first-party and low-frequency
 * aggregator providers. A successful source does not cancel other sources;
 * cross-source duplicates are merged before the review store is reached.
 */
export async function collectAggregatedBundle(qid, options = {}) {
  const school = identity(qid);
  if (!school) return { items: [], stats: { skipped: 'identity' }, candidates: [] };
  const now = options.now ?? Date.now();
  const errors = [];
  const raw = [];
  const providerCounts = { google: 0, gdelt: 0, official: 0 };
  const fetchText = options.fetchText || aggregateFetchText;
  const googleEnabled = options.google ?? (process.env.NEWS_GOOGLE_NEWS_ENABLED === '1'
    && (process.env.NEWS_AGGREGATE_SCOPE === 'all' || PILOT_QIDS.has(qid)));
  const gdeltEnabled = options.gdelt ?? (process.env.NEWS_GDELT_ENABLED !== '0'
    && (process.env.NEWS_AGGREGATE_SCOPE === 'all' || PILOT_QIDS.has(qid)));

  let officialItems = [];
  try {
    officialItems = await collectNews(qid, { ...options, allSources: true, media: true });
    providerCounts.official = officialItems.length;
    raw.push(...officialItems.map(item => ({
      ...item,
      provider: item.sourceType === 'official' ? 'official_parallel' : 'media_parallel',
      publisher: item.source,
    })));
  } catch (error) {
    errors.push({ provider: 'official', code: error.category || error.name, status: error.status });
  }

  const tasks = [];
  if (googleEnabled) {
    tasks.push((async () => {
      const url = googleNewsRSSURL(school, { days: options.googleDays || 7 });
      const body = await fetchText(url, { timeoutMs: options.timeoutMs || 10000 });
      const rows = parseGoogleNews(body, school, { now });
      providerCounts.google = rows.length;
      raw.push(...rows);
    })().catch(error => {
      errors.push({ provider: 'google_news', code: error.category || 'request-failed',
        status: error.status || 0, retryAfterMs: error.retryAfterMs || 0 });
      throw error;
    }));
  }
  if (gdeltEnabled) {
    tasks.push((async () => {
      const { url } = gdeltQuery(school, { timespan: options.gdeltTimespan || '7d' });
      const body = await fetchText(url, { timeoutMs: options.timeoutMs || 10000 });
      const rows = parseGDELT(body, school, { now });
      providerCounts.gdelt = rows.length;
      raw.push(...rows);
    })().catch(error => {
      errors.push({ provider: 'gdelt', code: error.category || 'request-failed',
        status: error.status || 0, retryAfterMs: error.retryAfterMs || 0 });
      throw error;
    }));
  }

  // Provider failures are isolated. If first-party collection succeeded, the
  // school still has valid pending candidates and should not be marked failed.
  const providerOutcomes = await Promise.allSettled(tasks);
  const aggregatorFailure = providerOutcomes
    .filter(outcome => outcome.status === 'rejected')
    .map(outcome => outcome.reason)
    .find(error => error.status === 429 || error.status === 503);

  const merged = dedupeArticles(raw, school);
  const stateRecord = options.state?.read?.(qid) || {};
  const known = knownDepartmentURLs(qid, stateRecord);
  const candidates = [];
  const seenCandidate = new Set(known.map(url => url.replace(/\/$/, '')));
  for (const evidence of merged.evidence) {
    if (evidence.attribution !== 'canonical_school_domain') continue;
    const candidate = departmentCandidate(evidence.url, school, { known });
    if (!candidate || seenCandidate.has(candidate.url.replace(/\/$/, ''))) continue;
    seenCandidate.add(candidate.url.replace(/\/$/, ''));
    candidates.push(candidate);
  }
  if (options.aggregateStore && candidates.length) {
    options.aggregateStore.rememberCandidates(qid, candidates, now);
  }

  return {
    items: merged.items,
    evidence: merged.evidence,
    candidates,
    errors,
    providerCounts,
    duplicates: merged.duplicates,
    rateLimited: aggregatorFailure ? {
      status: aggregatorFailure.status,
      retryAfterMs: aggregatorFailure.retryAfterMs || 60000,
    } : null,
  };
}
