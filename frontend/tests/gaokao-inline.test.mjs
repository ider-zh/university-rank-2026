import test from 'node:test';
import assert from 'node:assert/strict';
import { labels, languages } from '../src/lib/gaokao-copy.ts';

test('all locales describe a single admission year without provenance or trend copy', () => {
  for (const lang of languages) {
    for (const text of Object.values(labels(lang))) {
      assert.ok(text.trim());
      assert.doesNotMatch(text, /gaokao\.cn|趋势|trend|出典|来源|待核|QID|school_id/i);
    }
  }
});
