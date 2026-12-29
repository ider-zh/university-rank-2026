import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';
import { readFile } from 'node:fs/promises';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { openStore } from '../../api/news/store.mjs';

let draining = false;

// Bound the collector's lifetime even if an upstream request hangs.
if (!isMainThread) {
  const params = typeof workerData === 'string' ? { qid: workerData } : workerData;
  const { failureCode } = await import('./discovery/network.mjs');
  const started = Date.now();
  const attempts = [];
  const hooks = {
    onAttempt: ({stage,count,stale}) => {
      if (count !== undefined) attempts.push([stage,stale ? 'stale' : count]);
    },
    onError: (stage,error) => attempts.push([stage,failureCode(error)]),
  };
  let payload;
  if (params.aggregate) {
    const { collectAggregatedBundle } = await import('./discovery/aggregate-runner.mjs');
    payload = await collectAggregatedBundle(params.qid, hooks);
  } else {
    const { collectNews } = await import('./discovery/collect.mjs');
    payload = await collectNews(params.qid, hooks);
  }
  const rows = Array.isArray(payload) ? payload : payload.items;
  if (!rows.length) console.warn('empty', params.qid, Date.now()-started, JSON.stringify(attempts));
  parentPort.postMessage(payload);
}

function collect(qid, options = {}) {
  const worker = new Worker(new URL(import.meta.url), {
    workerData: { qid, aggregate: !!options.aggregate },
  });
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(Error('Collector timeout')), 120_000);
    worker.once('message', resolve);
    worker.once('error', reject);
    worker.once('exit', () => {
      clearTimeout(timer);
      reject(Error('Collector exited'));
    });
  }).finally(() => worker.terminate());
}

export async function refresh(store, ids, {
  fetchItems = collect, ttl = 0, pending = false, now = Date.now, scheduled = false, newSources,
  aggregate = false, aggregateStore = null, leases = null,
} = {}) {
  if (!ids.length) throw Error('Supply one or more catalog QIDs');
  if (!scheduled) ids.forEach(store.check);
  const failed = [];
  for (const id of new Set(ids)) {
    if (draining) break;
    if (scheduled && !store.has(id)) continue;
    if (now() - Date.parse(store.updatedAt(id)) < ttl && !newSources?.has(id)) continue;
    const lease = leases?.get(id);
    try {
      const fetched = await fetchItems(id, { aggregate });
      const bundle = Array.isArray(fetched) ? { items: fetched } : fetched;
      let rows = Array.isArray(bundle.items) ? bundle.items : [];
      if (aggregate && !rows.length && bundle.errors?.length) {
        const error = new Error(bundle.rateLimited ? 'aggregator-rate-limited' : 'aggregate-failed');
        error.retryAfterMs = bundle.rateLimited?.retryAfterMs;
        error.bundle = bundle;
        throw error;
      }
      let duplicateCount = bundle.duplicates || 0;
      if (aggregateStore) {
        const before = rows.length;
        rows = aggregateStore.filterNew(id, rows);
        duplicateCount += before - rows.length;
      }
      if (!rows.length && aggregate && aggregateStore && lease) {
        aggregateStore.completeRun(lease.runId, {
          finishedAt: now(), status: 'ok', fetched: bundle.items?.length || 0,
          accepted: 0, duplicates: duplicateCount, candidates: bundle.candidates?.length || 0,
          google: bundle.providerCounts?.google || 0, gdelt: bundle.providerCounts?.gdelt || 0,
          official: bundle.providerCounts?.official || 0,
        });
        aggregateStore.succeed(id, lease.token, { now: now(), accepted: 0, duplicates: duplicateCount });
        leases.delete(id);
        continue;
      }
      // Aggregator and newly discovered external items always wait for review.
      store.ingest(id, rows, { pending: aggregate || pending, now: new Date(now()) });
      aggregateStore?.remember(id, rows, now());
      if (aggregateStore && lease) {
        aggregateStore.completeRun(lease.runId, {
          finishedAt: now(), status: 'ok', fetched: bundle.items?.length || rows.length,
          accepted: rows.length, duplicates: duplicateCount, candidates: bundle.candidates?.length || 0,
          google: bundle.providerCounts?.google || 0, gdelt: bundle.providerCounts?.gdelt || 0,
          official: bundle.providerCounts?.official || 0,
        });
        aggregateStore.succeed(id, lease.token, {
          now: now(), accepted: rows.length, duplicates: duplicateCount,
        });
        leases.delete(id);
      }
      console.log(id, aggregate ? 'aggregate pending' : 'updated', rows.length);
    } catch (error) {
      const retryAfterMs = error.retryAfterMs || error.bundle?.rateLimited?.retryAfterMs || 0;
      if (aggregateStore && lease) {
        aggregateStore.completeRun(lease.runId, {
          finishedAt: now(), status: 'failed', errorCode: error.message.slice(0, 64),
        });
        aggregateStore.fail(id, lease.token, { now: now(), retryAfterMs, errorCode: error.message });
        leases.delete(id);
      }
      console.error(id, 'refresh failed', error.name);
      failed.push(id);
    }
  }
  return failed;
}

async function run(store, [command, ...args]) {
  const pending = process.env.NEWS_REVIEW === 'pending';
  if (command === 'import' && args.length === 2) {
    store.check(args[0]);
    store.ingest(args[0], JSON.parse(await readFile(args[1], 'utf8')), { pending });
  } else if (command === 'review' && args.length === 3) {
    store.review(...args);
  } else if (command === 'once') {
    if ((await refresh(store, args, { pending })).length) process.exitCode = 1;
  } else if (command === 'loop') {
    process.on('SIGTERM', () => { draining = true; });
    const { openState } = await import('./discovery/state.mjs');
    const catalog = await import('./discovery/catalog.mjs');
    const { sources, supplements } = await import('./discovery/sources.mjs');
    const state = openState();
    const { openAggregateStore } = await import('./discovery/aggregate-store.mjs');
    let aggregateStore;
    let aggregateRunning = false;
    let regularAt = 0;
    let version;
    const seen = new Map();
    while (!draining) {
      catalog.reloadRoster();
      const regular = version !== catalog.release || Date.now() >= regularAt;
      version = catalog.release;
      const due = new Set();
      const published = regular && store.published();
      const records = state.snapshot();
      // A recent primary refresh predating a new newsroom does not cover that newsroom.
      const newSources = new Set();
      if (regular) for (const [id, profiles] of supplements) {
        const checks = records.get(id)?.supplement;
        if (!Array.isArray(checks) || profiles.some(p => !checks.some(c => c.url === p.list))) newSources.add(id);
      }
      for (const id of catalog.schools.keys()) {
        const active = records.get(id)?.active;
        if (regular && (sources.has(id) || published.has(id))) due.add(id);
        if (!active) continue;
        if (regular || (seen.get(id) !== active.verifiedAt &&
          !(Date.parse(store.updatedAt(id)) >= active.verifiedAt))) due.add(id);
        seen.set(id,active.verifiedAt);
      }
      if (due.size) await refresh(store, [...due], { pending, scheduled:true, newSources, ttl: regular ? 6 * 3600_000 : 0 });
      if (draining) break;
      if (process.env.NEWS_AGGREGATE_ENABLED === '1' && !aggregateRunning) {
        aggregateStore ??= openAggregateStore();
        const eligibleIds = [...schools.keys()].filter(id => store.has(id));
        aggregateStore.ensureSchedule(
          eligibleIds,
          Date.now(),
          Number(process.env.NEWS_AGGREGATE_SPREAD_MS) || 86400_000,
        );
        const limit = Math.max(1, Math.min(10, Number(process.env.NEWS_AGGREGATE_BATCH) || 3));
        const claimed = aggregateStore.claim(Date.now(), { limit });
        if (claimed.length) {
          aggregateRunning = true;
          const leases = new Map();
          const nowMs = Date.now();
          for (const { qid, token } of claimed) {
            leases.set(qid, { token, runId: aggregateStore.startRun(qid, nowMs) });
          }
          try {
            await refresh(store, claimed.map(c => c.qid), {
              pending: true, scheduled: true, aggregate: true, aggregateStore, leases,
              now: Date.now, ttl: 0,
            });
          } finally {
            for (const [qid, lease] of leases) {
              aggregateStore.completeRun(lease.runId, {
                status: 'deferred', errorCode: 'lease-released',
              });
              aggregateStore.fail(qid, lease.token, { errorCode: 'lease-released' });
            }
            aggregateRunning = false;
          }
        }
      }
      if (!regular) { await sleep(30000); continue; }
      try {
        const { enrich } = await import('./details.mjs');
        await enrich(() => draining);
      } catch (error) {
        console.warn('Details deferred', error.name);
      }
      regularAt = Date.now() + 30 * 60_000;
      await sleep(30000);
    }
    state.close();
  } else {
    throw Error('Use import QID FILE, review QID URL STATUS, once QID [...], or loop');
  }
}

if (isMainThread && process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const store = openStore();
  try {
    await run(store, process.argv.slice(2));
  } finally {
    store.close();
  }
}
