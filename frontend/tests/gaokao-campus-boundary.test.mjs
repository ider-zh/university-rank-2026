import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gaokaoAllowed } from '../src/lib/gaokao-gate.mjs';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const read = (path) => readFileSync(resolve(root, path), 'utf8');
test('English and Japanese routes do not mount or load the gaokao module', () => {
  for (const locale of ['en', 'ja']) {
    assert.equal(gaokaoAllowed({ locale, countryCode: 'CN', mapped: true }), false);
  }
  const component = read('src/components/Gaokao.tsx');
  // The gate is in the default export before SchoolLines (and its fetch
  // effects), so blocked locales return null instead of issuing requests.
  const gatePosition = component.indexOf('gaokaoAllowed(');
  const catalogFetchPosition = component.indexOf('schoolCatalog(site, code,');
  assert.ok(gatePosition >= 0 && catalogFetchPosition >= 0);
  assert.ok(gatePosition < catalogFetchPosition);
});
