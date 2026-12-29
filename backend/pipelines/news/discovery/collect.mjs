import { pathToFileURL } from 'node:url';
import { futurity, eureka, releases, readRelease, parseFeed, parseList, readArticle, searchResults, sources, secondary, supplements } from './sources.mjs';
import { identity, schools } from './catalog.mjs';
import { articleURL, latestItems, selectItems } from './items.mjs';
import { openState } from './state.mjs';
import { downloader } from './network.mjs';
import { verifiedItems } from './verified.mjs';
import { dedupeArticles } from './aggregate.mjs';

export { identity, selectItems };

async function mediaSearch(school, load, profile) {
  const search = new URL(profile.list);
  if (profile === futurity) search.searchParams.set('s', school.query);
  const find = profile === futurity ? searchResults : releases;
  const read = profile === futurity ? readArticle : readRelease;
  const links = find(await load(search.href), school).map(link => articleURL(link, profile));
  const candidates = [...new Set(links.filter(Boolean))].slice(0, 6);
  const articles = [];
  let failure;
  for (const url of candidates) {
    try {
      const row = read(await load(url), url, school);
      if (row) articles.push(row);
    } catch (error) {
      failure = error;
      if ([403, 429].includes(error.status)) break;
    }
  }
  if (failure && !articles.length) throw failure;
  return articles;
}

/** Return fresh records only. An empty result must not replace previously stored news. */
export async function collectNews(qid, options = {}) {
  if (!schools.has(qid)) return [];
  const { state, now = Date.now(), onError = () => {}, onAttempt = () => {} } = options;
  const store = state || openState(options.dbPath);
  const load = options.load || downloader(store, 12);
  try {
    const school = identity(qid);
    const { active, previous } = store.read(qid);
    const steps = [];
    const extra = supplements.get(qid) || [];
    for (const profile of [sources.get(qid), secondary.get(qid), ...extra].filter(Boolean)) {
      const read = extra.includes(profile) && load.discovered ? load.discovered : load;
      if (profile.feed) steps.push(['feed', profile.feed, async () => parseFeed(await read(profile.feed)), profile]);
      if (profile.rows) steps.push(['list', profile.list, async () => parseList(await read(profile.list), profile), profile]);
    }
    // An activated replacement gets the next refresh even if the former feed still has old stories.
    for (const entry of [previous, active]) {
      if (school && entry) steps.unshift(['discovered', entry.url, () =>
        verifiedItems(entry, school, load.discovered || load, now)]);
    }
    const evaluate = async ([stage, url, read, profile]) => {
      const rows = await read();
      const items = profile ? selectItems(rows, profile, now) : rows;
      const stale = !items.length && !!profile && selectItems(rows, profile, now, { maxAgeMs: Infinity }).length > 0;
      onAttempt({ stage, url, count: items.length, ...(stale && { stale }) });
      return { url, items };
    };

    if (options.allSources) {
      const outcomes = await Promise.allSettled(steps.map(step => evaluate(step)));
      const collected = [];
      const successfulURLs = [];
      let failed = false;
      outcomes.forEach((outcome, index) => {
        const [stage, url] = steps[index];
        if (outcome.status === 'fulfilled') {
          if (outcome.value.items.length) {
            collected.push(...outcome.value.items.map(item => ({
              ...item, provider: item.sourceType === 'official' ? 'official_parallel' : 'media_parallel',
            })));
            successfulURLs.push(outcome.value.url);
          }
        } else {
          failed = true;
          onAttempt({ stage, url, error: outcome.reason.message });
          onError(stage, outcome.reason);
        }
      });
      if (collected.length) {
        const newest = collected.map(item => Date.parse(item.publishedAt)).sort((a, b) => b - a)[0];
        store.update(qid, () => ({ lastSuccess: now, lastSource: successfulURLs[0], sourceFailures: 0,
          latestPublished: newest, emptySince: null, checkedAt: now }));
      } else if (steps.length) {
        store.update(qid, data => ({
          checkedAt: now, sourceFailures: failed ? (data.sourceFailures || 0) + 1 : 0,
          emptySince: data.emptySince ?? now,
        }));
      }
      if (school && options.media !== false) {
        const mediaOutcomes = await Promise.allSettled([futurity, eureka].map(async profile => {
          const items = selectItems(await mediaSearch(school, load, profile), profile, now)
            .map(item => ({ ...item, provider: 'media_parallel' }));
          onAttempt({ stage: 'media', url: profile.list, count: items.length });
          return items;
        }));
        mediaOutcomes.forEach((outcome, index) => {
          if (outcome.status === 'fulfilled') collected.push(...outcome.value);
          else {
            const profile = [futurity, eureka][index];
            onAttempt({ stage: 'media', url: profile.list, error: outcome.reason.message });
            onError('media', outcome.reason);
          }
        });
      }
      return dedupeArticles(collected, school || { owns: () => false }).items;
    }

    let failed = false;
    const collected = [];
    const coverage = extra.length ? { supplement: [] } : {};
    for (const step of steps) {
      const [stage, url, , profile] = step;
      // A separate newsroom can publish while the primary feed still has valid older articles.
      const independent = extra.includes(profile);
      if (collected.length && !independent) continue;
      try {
        const { items } = await evaluate(step);
        if (independent) coverage.supplement.push({ url, checkedAt: now, count: items.length });
        if (items.length) collected.push({ url, items });
      } catch (error) {
        failed = true;
        if (independent) coverage.supplement.push({ url, checkedAt: now, failed: true });
        onAttempt({ stage, url, error: error.message });
        onError(stage, error);
      }
    }
    if (collected.length) {
      const items = collected.length === 1 ? collected[0].items : latestItems(collected.flatMap(result => result.items));
      const latest = collected.find(result => result.items.includes(items[0]));
      store.update(qid, () => ({ ...coverage, lastSuccess: now, lastSource: latest.url, sourceFailures: 0,
        latestPublished: Date.parse(items[0].publishedAt), emptySince: null, checkedAt: now }));
      return items;
    }
    if (steps.length) store.update(qid, data => ({
      ...coverage, checkedAt: now, sourceFailures: failed ? (data.sourceFailures || 0) + 1 : 0,
      emptySince: data.emptySince ?? now,
    }));
    if (school && options.media !== false) {
      for (const profile of [futurity, eureka]) {
        try {
          const items = selectItems(await mediaSearch(school, load, profile), profile, now);
          onAttempt({ stage: 'media', url: profile.list, count: items.length });
          if (items.length) return items;
        } catch (error) {
          onAttempt({ stage: 'media', url: profile.list, error: error.message });
          onError('media', error);
        }
      }
    }
    return [];
  } finally {
    if (!state) store.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const qid = process.argv[2];
  if (!schools.has(qid)) throw new Error('Usage: node backend/pipelines/news/discovery/collect.mjs <catalog QID>');
  const items = await collectNews(qid, { onError: (stage, error) => console.error(stage, error.message) });
  console.log(JSON.stringify(items, null, 2));
}
