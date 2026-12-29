import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { refresh } from '../backend/pipelines/news/refresh.mjs';
import { openStore } from '../backend/api/news/store.mjs';
import { openAggregateStore } from '../backend/pipelines/news/discovery/aggregate-store.mjs';

const qid = 'Q13371';
const t0 = Date.parse('2026-12-23T12:00:00Z');
const t1 = Date.parse('2026-12-24T12:00:00Z');
const t2 = Date.parse('2026-12-26T12:00:00Z');
const item = {
  title: 'Harvard aggregate candidate',
  url: 'https://news.harvard.edu/gazette/story/2026/12/aggregate-test/',
  publishedAt: '2026-12-24T01:00:00.000Z',
  source: 'Harvard Gazette',
  language: 'en',
  sourceType: 'official',
};

function leaseAt(aggregate, now) {
  const claimed = aggregate.claim(now, { limit: 1 });
  assert.equal(claimed.length, 1);
  const { token } = claimed[0];
  const runId = aggregate.startRun(qid, now);
  return new Map([[qid, { token, runId }]]);
}

test('aggregate refresh sends new rows to pending review and suppresses persistent duplicates', async () => {
  const dir = mkdtempSync(join(tmpdir(), 'news-aggregate-175-'));
  const dbPath = join(dir, 'news.sqlite');
  const statePath = join(dir, 'aggregate.sqlite');
  const store = openStore(dbPath, new Set([qid]));
  const aggregate = openAggregateStore(statePath);
  try {
    aggregate.ensureSchedule([qid], t0);
    const leases = leaseAt(aggregate, t1);
    let ingestCalls = 0;
    const fetchItems = async () => {
      ingestCalls++;
      return { items: [item], duplicates: 0, providerCounts: { official: 1 } };
    };
    const failed = await refresh(store, [qid], {
      scheduled: true, aggregate: true, aggregateStore: aggregate, leases,
      now: () => t1, fetchItems,
    });
    assert.deepEqual(failed, []);
    const db = new DatabaseSync(dbPath);
    const rows = db.prepare("SELECT status FROM news WHERE qid=? AND url=?").all(qid, item.url);
    db.close();
    assert.equal(rows[0].status, 'pending');
    assert.equal(ingestCalls, 1);

    const secondLeases = leaseAt(aggregate, t2);
    const second = await refresh(store, [qid], {
      scheduled: true, aggregate: true, aggregateStore: aggregate, leases: secondLeases,
      now: () => t2, fetchItems,
    });
    assert.deepEqual(second, []);
    assert.equal(ingestCalls, 2, 'collector may run, but duplicate rows are not ingested again');
    const metrics = aggregate.metrics('2026-12-26');
    assert.equal(metrics.runs.succeeded, 1);
    assert.equal(metrics.runs.accepted, 0);
  } finally {
    aggregate.close();
    store.close();
    rmSync(dir, { recursive: true, force: true });
  }
});
