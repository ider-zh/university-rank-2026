import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PRODUCTION_API_BASE,
  resolveProfileApiBase,
} from '../src/lib/runtime-config.mjs';

test('explicit build/runtime API base wins and trailing slashes are removed', () => {
  assert.equal(
    resolveProfileApiBase({ PUBLIC_PROFILE_API_BASE: 'https://gateway.example/api/' }),
    'https://gateway.example/api',
  );
  assert.equal(
    resolveProfileApiBase({ PUBLIC_API_BASE: 'https://news.example/' }),
    'https://news.example',
  );
  assert.equal(resolveProfileApiBase({ PUBLIC_PROFILE_API_BASE: '' }), '');
});

test('production website defaults to the dedicated API host', () => {
  for (const hostname of ['unirank.net', 'www.unirank.net', 'university-rank-2026.pages.dev']) {
    assert.equal(
      resolveProfileApiBase({}, { hostname }),
      PRODUCTION_API_BASE,
      hostname,
    );
  }
});

test('local and preview hosts stay same-origin unless explicitly configured', () => {
  for (const hostname of ['localhost', '127.0.0.1', 'preview.pages.dev']) {
    assert.equal(resolveProfileApiBase({}, { hostname }), '', hostname);
  }
  assert.equal(resolveProfileApiBase(), '');
});
