import test from 'node:test';
import assert from 'node:assert/strict';
import {
  gaokaoAllowed,
  resolveProvinceId,
  validProvinceChoice,
  rememberProvince,
  readRememberedProvince,
  fetchGeoProvince,
} from '../src/lib/gaokao-gate.mjs';

const choices = [{ id: 33 }, { id: 11 }, { id: 31 }];

test('gaokao only mounts for Chinese-language mainland pages with a mapping', () => {
  assert.equal(gaokaoAllowed({ locale: 'zh', countryCode: 'CN', mapped: true }), true);
  for (const input of [
    { locale: 'en', countryCode: 'CN' },
    { locale: 'ja', countryCode: 'CN' },
    { locale: 'zh', countryCode: 'US' },
    { locale: 'zh', countryCode: 'HK' },
    { locale: 'zh', countryCode: 'TW' },
    { locale: 'zh', countryCode: 'CN', mapped: false },
  ]) {
    assert.equal(gaokaoAllowed(input), false, JSON.stringify(input));
  }
  // Mapping is required explicitly; omitted country defaults to CN because the
  // admissions dataset itself only contains mainland institutions.
  assert.equal(gaokaoAllowed({ locale: 'zh' }), true);
});

test('province resolution follows URL, memory, geo then selector', () => {
  const base = { choices, storedId: '11', geoId: '31' };
  assert.deepEqual(
    resolveProvinceId({ ...base, urlPresent: true, urlId: '33' }),
    { id: '33', source: 'url' }
  );
  assert.deepEqual(
    resolveProvinceId({ ...base, urlPresent: false }),
    { id: '11', source: 'memory' }
  );
  assert.deepEqual(
    resolveProvinceId({ ...base, urlPresent: false, storedId: '99' }),
    { id: '31', source: 'geo' }
  );
  assert.deepEqual(
    resolveProvinceId({ choices, urlPresent: false }),
    { id: '', source: 'selector' }
  );
});

test('an explicit empty URL province resets and blocks automatic fallback', () => {
  assert.deepEqual(
    resolveProvinceId({ urlPresent: true, urlId: '', storedId: '11', geoId: '31', choices }),
    { id: '', source: 'url-reset' }
  );
});

test('invalid URL ids fall through while unknown geo/stored ids are ignored', () => {
  assert.equal(validProvinceChoice('99', choices), '');
  assert.deepEqual(
    resolveProvinceId({ urlPresent: true, urlId: '99', storedId: '11', choices }),
    { id: '11', source: 'memory' }
  );
});

test('manual province choice persists and can be cleared', () => {
  const map = new Map();
  const storage = { getItem: (k) => (map.has(k) ? map.get(k) : null), setItem: (k, v) => map.set(k, v), removeItem: (k) => map.delete(k) };
  rememberProvince('33', storage);
  assert.equal(readRememberedProvince(storage), '33');
  rememberProvince('', storage);
  assert.equal(readRememberedProvince(storage), '');
});

test('geo client fails closed to null on non-200, malformed body and abort', async () => {
  const ok = await fetchGeoProvince('', {
    fetchImpl: async () => new Response(JSON.stringify({ provinceId: '33' }), { status: 200 }),
  });
  assert.equal(ok, '33');
  const badStatus = await fetchGeoProvince('', { fetchImpl: async () => new Response(null, { status: 503 }) });
  assert.equal(badStatus, null);
  const badBody = await fetchGeoProvince('', { fetchImpl: async () => new Response('not json', { status: 200 }) });
  assert.equal(badBody, null);
  const aborted = await fetchGeoProvince('', { timeoutMs: 1, fetchImpl: () => new Promise((_, reject) => setTimeout(reject, 50)) });
  assert.equal(aborted, null);
});
