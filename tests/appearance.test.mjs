import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const script = readFileSync(new URL('../src/lib/appearance.js', import.meta.url), 'utf8');
const key = 'unirank.appearance';
function page({ initial, dark = false, denied = false, legacy = false } = {}) {
  const values = new Map([[key, initial]]);
  const dataset = {};
  let selector = null;
  const listeners = {};
  const listen = (type, callback) => { listeners[type] = callback; };
  const os = { matches: dark, ...(legacy
    ? { addListener: callback => listen('media', callback) }
    : { addEventListener: (_, callback) => listen('media', callback) }) };
  const localStorage = {
    getItem(name) { if (denied) throw Error(); return values.get(name); },
    setItem(name, value) { if (denied) throw Error(); values.set(name, value); },
    removeItem(name) { if (denied) throw Error(); values.delete(name); },
  };
  const document = {
    documentElement: { dataset },
    addEventListener: listen,
    querySelector: q => q === '[data-appearance-select]' ? selector : null,
  };
  runInNewContext(script, { document, localStorage, window: { addEventListener: listen, matchMedia: () => os } });
  const firstPaint = { ...dataset };
  selector = {
    getAttribute: () => 'Appearance',
    matches: q => q === '[data-appearance-select]',
    get selectedOptions() { return [{ text: this.value }]; },
  };
  listeners.DOMContentLoaded();
  return {
    firstPaint, dataset, values, selector, listeners,
    choose(value) { selector.value = value; listeners.change({ target: selector }); },
    switchOS(matches) { os.matches = matches; listeners.media(); },
  };
}

test('a valid choice takes precedence before first paint and survives an OS change', () => {
  const p = page({ initial: 'dark' });
  assert.deepEqual(p.firstPaint, { appearance: 'dark', theme: 'dark' });
  assert.equal(p.selector.value, 'dark');
  p.choose('light');
  p.switchOS(true);
  assert.equal(p.dataset.theme, 'light');
  assert.equal(p.values.get(key), 'light');
  p.choose('system');
  assert.equal(p.values.has(key), false);
  assert.equal(p.dataset.theme, 'dark');
  p.switchOS(false);
  assert.equal(p.dataset.theme, 'light');
  assert.match(p.selector.title, /system/);
});

test('invalid values fall back to system and tab changes and page restores refresh the picker', () => {
  const p = page({ initial: 'stale', dark: true, legacy: true });
  assert.deepEqual(p.firstPaint, { appearance: 'system', theme: 'dark' });
  p.switchOS(false);
  assert.equal(p.dataset.theme, 'light');
  p.values.set(key, 'dark');
  p.listeners.storage({ key: 'unrelated' });
  assert.equal(p.selector.value, 'system');
  p.listeners.storage({ key });
  assert.equal(p.selector.value, 'dark');
  p.values.clear();
  p.listeners.storage({ key: null });
  assert.equal(p.selector.value, 'system');
  p.values.set(key, 'light');
  p.listeners.pageshow({ persisted: true });
  assert.equal(p.selector.value, 'light');
});

test('denied storage permits the choice in this document without handling unrelated fields', () => {
  const p = page({ denied: true });
  p.choose('dark');
  p.listeners.change({ target: { matches: () => false, value: 'light' } });
  p.listeners.pageshow({ persisted: true });
  assert.equal(p.dataset.theme, 'dark');
  assert.equal(p.selector.value, 'dark');
  p.choose('system');
  assert.equal(p.dataset.theme, 'light');
  p.switchOS(true);
  assert.equal(p.dataset.theme, 'dark');
});
