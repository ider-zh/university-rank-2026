import { pathToFileURL } from 'node:url';
import { futurity, eureka, releases, readRelease, parseFeed, parseList, readArticle, searchResults, sources, secondary } from './sources.mjs';
import { identity, schools } from './catalog.mjs';
import { articleURL, selectItems } from './items.mjs';
import { openState } from './state.mjs';
import { downloader } from './network.mjs';
import { verifiedItems } from './verified.mjs';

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
    for (const profile of [sources.get(qid), secondary.get(qid)].filter(Boolean)) {
      if (profile.feed) steps.push(['feed', profile.feed, async () => parseFeed(await load(profile.feed)), profile]);
      if (profile.rows) steps.push(['list', profile.list, async () => parseList(await load(profile.list), profile), profile]);
    }
    // An activated replacement gets the next refresh even if the former feed still has old stories.
    for (const entry of [previous, active]) {
      if (school && entry) steps.unshift(['discovered', entry.url, () =>
        verifiedItems(entry, school, load.discovered || load, now)]);
    }
    let failed = false;
    for (const [stage, url, read, profile] of steps) {
      try {
        const rows = await read();
        const items = profile ? selectItems(rows, profile, now) : rows;
        const stale = !items.length && !!profile && selectItems(rows, profile, now, { maxAgeMs: Infinity }).length > 0;
        onAttempt({ stage, url, count: items.length, ...(stale && { stale }) });
        if (!items.length) continue;
        store.update(qid, () => ({ lastSuccess: now, lastSource: url, sourceFailures: 0,
          latestPublished: Date.parse(items[0].publishedAt), emptySince: null, checkedAt: now }));
        return items;
      } catch (error) {
        failed = true;
        onAttempt({ stage, url, error: error.message });
        onError(stage, error);
      }
    }
    if (steps.length) store.update(qid, data => ({
      checkedAt: now, sourceFailures: failed ? (data.sourceFailures || 0) + 1 : 0,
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
  if (!schools.has(qid)) throw new Error('Usage: node scripts/news/collect.mjs <catalog QID>');
  const items = await collectNews(qid, { onError: (stage, error) => console.error(stage, error.message) });
  console.log(JSON.stringify(items, null, 2));
}
