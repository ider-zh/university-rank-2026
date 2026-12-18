import { Worker, isMainThread, parentPort, workerData } from 'node:worker_threads';
import { readFile } from 'node:fs/promises';
import { setTimeout as sleep } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';
import { openStore } from './store.mjs';

// Bound the collector's lifetime even if an upstream request hangs.
if (!isMainThread) {
  const { collectNews } = await import('../../scripts/news/collect.mjs');
  const { failureCode } = await import('../../scripts/news/network.mjs');
  const started = Date.now();
  const attempts = [];
  const rows = await collectNews(workerData, {
    onAttempt: ({stage,count,stale}) => {
      if (count !== undefined) attempts.push([stage,stale ? 'stale' : count]);
    },
    onError: (stage,error) => attempts.push([stage,failureCode(error)]),
  });
  if (!rows.length) console.warn('empty',workerData,Date.now()-started,JSON.stringify(attempts));
  parentPort.postMessage(rows);
}

function collect(qid) {
  const worker = new Worker(new URL(import.meta.url), { workerData: qid });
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
  fetchItems = collect, ttl = 0, pending = false, now = Date.now,
} = {}) {
  if (!ids.length) throw Error('Supply one or more catalog QIDs');
  ids.forEach(store.check);
  const failed = [];
  for (const id of new Set(ids)) {
    if (now() - Date.parse(store.updatedAt(id)) < ttl) continue;
    try {
      store.ingest(id, await fetchItems(id), { pending, now: new Date(now()) });
      console.log(id, 'updated');
    } catch (error) {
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
    const ids = (process.env.NEWS_QIDS || '').split(',').filter(Boolean);
    const { openState } = await import('../../scripts/news/state.mjs');
    const { schools } = await import('../../scripts/news/catalog.mjs');
    const state = openState();
    let regularAt = 0;
    const seen = new Map();
    for (;;) {
      const regular = Date.now() >= regularAt;
      const due = new Set(regular ? ids : []);
      for (const id of schools.keys()) {
        const active = state.read(id).active;
        if (!active) continue;
        if (regular || (seen.get(id) !== active.verifiedAt &&
          !(Date.parse(store.updatedAt(id)) >= active.verifiedAt))) due.add(id);
        seen.set(id,active.verifiedAt);
      }
      if (due.size) await refresh(store, [...due], { pending, ttl: regular ? 6 * 3600_000 : 0 });
      if (!regular) { await sleep(30000); continue; }
      try {
        const { enrich } = await import('./details.mjs');
        await enrich();
      } catch (error) {
        console.warn('Details deferred', error.name);
      }
      regularAt = Date.now() + 30 * 60_000;
      await sleep(30000);
    }
  } else {
    throw Error('Use import QID FILE, review QID URL STATUS, once QID [...], or loop with NEWS_QIDS');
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
