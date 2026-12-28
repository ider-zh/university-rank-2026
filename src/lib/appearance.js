// Inlined in the document head so a saved preference applies before first paint.
(() => {
  const root = document.documentElement;
  const key = 'unirank.appearance';
  const os = window.matchMedia?.('(prefers-color-scheme: dark)');
  const normalize = value => value === 'dark' || value === 'light' ? value : 'system';
  let preference = 'system';

  function paint() {
    root.dataset.appearance = preference;
    root.dataset.theme = preference === 'system' ? (os?.matches ? 'dark' : 'light') : preference;
    const picker = document.querySelector('[data-appearance-select]');
    if (picker) {
      picker.value = preference;
      picker.title = picker.getAttribute('aria-label') + ' · ' + picker.selectedOptions[0].text;
    }
  }

  function restore() {
    try { preference = normalize(localStorage.getItem(key)); }
    catch { /* In private storage modes keep this document's choice. */ }
    paint();
  }

  restore();
  document.addEventListener('DOMContentLoaded', paint, { once: true });
  document.addEventListener('change', event => {
    if (!event.target.matches?.('[data-appearance-select]')) return;
    preference = normalize(event.target.value);
    paint();
    try {
      if (preference === 'system') localStorage.removeItem(key);
      else localStorage.setItem(key, preference);
    } catch { /* Storage is optional. */ }
  });
  if (os?.addEventListener) os.addEventListener('change', paint);
  else os?.addListener?.(paint);
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) restore();
  });
  window.addEventListener('pageshow', event => { if (event.persisted) restore(); });
})();
