import test from 'node:test';
import assert from 'node:assert/strict';
import { openAggregateStore } from './aggregate-store.mjs';

const dayStart = Date.parse('2026-12-23T00:00:00.000Z');

function item(url, title = 'Story') {
  return { title, url, publishedAt: '2026-12-23T01:00:00.000Z', source: 'Example', language: 'en' };
}

test('daily schedule spreads, claims once, checkpoints success and reports metrics', () => {
  const store = openAggregateStore(':memory:');
  store.ensureSchedule(['Q1', 'Q2'], dayStart);
  const claimed = store.claim(dayStart + 86400000, { limit: 2 });
  assert.equal(claimed.length, 2);
  assert.equal(store.claim(dayStart + 86400000, { limit: 2 }).length, 0);
  for (const { qid, token } of claimed) {
    const runId = store.startRun(qid, dayStart + 86400000);
    store.completeRun(runId, { status: 'ok', fetched: 3, accepted: 2, duplicates: 1, google: 1 });
    assert.equal(store.succeed(qid, token, { now: dayStart + 86400000, accepted: 2, duplicates: 1 }), true);
  }
  const metrics = store.metrics('2026-12-24');
  assert.equal(metrics.runs.succeeded, 2);
  assert.equal(metrics.runs.accepted, 4);
  assert.equal(metrics.runs.duplicates, 2);
  assert.equal(metrics.schedule.completedToday, 2);
  store.close();
});

test('rate-limited failures back off and are not immediately reclaimed', () => {
  const store = openAggregateStore(':memory:');
  store.ensureSchedule(['Q13371'], dayStart);
  const [{ qid, token }] = store.claim(dayStart + 86400000, { limit: 1 });
  const due = store.fail(qid, token, { now: dayStart + 86400000, retryAfterMs: 3600000 });
  assert.equal(due, dayStart + 90000000);
  assert.equal(store.claim(dayStart + 86400000 + 60000, { limit: 1 }).length, 0);
  assert.equal(store.claim(due + 1, { limit: 1 }).length, 1);
  store.close();
});

test('seen items and department candidates persist across restarts', () => {
  const store = openAggregateStore(':memory:');
  const rows = [item('https://example.org/a?utm_source=x'), item('https://example.org/b')];
  assert.equal(store.filterNew('Q1', rows).length, 2);
  store.remember('Q1', rows);
  assert.equal(store.filterNew('Q1', rows).length, 0);
  store.rememberCandidates('Q1', [{
    url: 'https://seas.example.edu/news/', kind: 'list', source: 'aggregate_official_article',
    status: 'unverified', from: 'https://seas.example.edu/news/a',
  }]);
  const metrics = store.metrics('2026-12-23');
  assert.equal(metrics.candidates.unverified, 1);
  store.close();
});
