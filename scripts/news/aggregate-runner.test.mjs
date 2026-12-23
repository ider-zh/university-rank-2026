import test from 'node:test';
import assert from 'node:assert/strict';
import { collectAggregatedBundle } from './aggregate-runner.mjs';
import { openState } from './state.mjs';

const now = Date.parse('2026-12-23T08:00:00Z');

test('aggregator failures are isolated and official links produce department candidates', async () => {
  const state = openState(':memory:');
  try {
    const gdelt = JSON.stringify({ articles: [{
      title: 'Engineering opens a building',
      url: 'https://seas.harvard.edu/news/building-2026',
      seendate: '20261223030000Z',
      domain: 'seas.harvard.edu',
      language: 'English',
    }] });
    const bundle = await collectAggregatedBundle('Q13371', {
      state,
      now,
      google: true,
      gdelt: true,
      load: async () => { throw Object.assign(Error('blocked'), { status: 503 }); },
      fetchText: async url => {
        if (url.includes('news.google.com')) {
          throw Object.assign(Error('429'), { status: 429, retryAfterMs: 60000 });
        }
        return gdelt;
      },
    });
    assert.equal(bundle.errors.some(e => e.provider === 'google_news'), true);
    assert.equal(bundle.items.length, 1);
    assert.equal(bundle.items[0].sourceType, 'official');
    assert.equal(bundle.candidates[0]?.url, 'https://seas.harvard.edu/news/');
    assert.equal(bundle.rateLimited.status, 429);
  } finally {
    state.close();
  }
});
