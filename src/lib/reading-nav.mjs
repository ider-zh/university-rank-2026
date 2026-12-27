// Reuse the regular links, including the history-aware return path and the current language context.
export function installReadingNav() {
  const title = document.querySelector('.reading-title');
  const header = title?.closest('.masthead');
  const nav = title?.closest('nav');
  if (!title || !header || !nav) return;

  const root = document.documentElement;
  let lastY = Math.max(0, window.scrollY);
  let queued = false;
  let navigating = false;
  let compact = false;

  function hide() {
    if (!compact) return;
    compact = false;
    header.removeAttribute('data-reading');
    header.style.removeProperty('--masthead-height');
    root.style.removeProperty('--school-nav-offset');
  }

  function show() {
    const cover = document.querySelector('.school-cover');
    const name = cover?.querySelector('h1')?.textContent?.trim();
    if (!name || cover.getBoundingClientRect().bottom > 0 ||
        root.scrollHeight < innerHeight * 2 || document.querySelector('dialog[open]')) return;
    title.textContent = name;
    title.title = name;
    header.style.setProperty('--masthead-height', header.getBoundingClientRect().height + 'px');
    header.setAttribute('data-reading', '');
    compact = true;
    const height = nav.getBoundingClientRect().height;
    // On a very short viewport leave room for the document, especially with large text.
    if (height > innerHeight * .3) return hide();
    root.style.setProperty('--school-nav-offset', height + 'px');
  }

  function check() {
    queued = false;
    const y = Math.max(0, window.scrollY);
    const delta = y - lastY;
    if (y < header.offsetHeight || navigating) {
      lastY = y;
      hide();
      return;
    }
    if (Math.abs(delta) < 12) return;
    lastY = y;
    if (header.contains(document.activeElement) && document.activeElement.matches(':focus-visible')) return;
    if (delta > 0) return hide();
    if (!compact) return show();
    const cover = document.querySelector('.school-cover');
    if (!cover || cover.getBoundingClientRect().bottom > 0) hide();
  }

  window.addEventListener('scroll', () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(check);
  }, { passive: true });
  const reset = () => {
    lastY = Math.max(0, window.scrollY);
    hide();
  };
  window.addEventListener('resize', reset);
  window.addEventListener('pageshow', reset);
  document.addEventListener('focusin', event => {
    if (!header.contains(event.target)) reset();
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && compact) {
      if (header.contains(document.activeElement)) document.activeElement.blur();
      reset();
    }
  });

  // Avoid covering a section heading during smooth in-page jumps or back navigation.
  let timer;
  const jumping = () => {
    navigating = true;
    reset();
    clearTimeout(timer);
    timer = setTimeout(() => { navigating = false; reset(); }, 1100);
  };
  document.addEventListener('click', event => {
    if (!event.button && !event.metaKey && !event.ctrlKey && !event.shiftKey &&
        event.target.closest?.('a[href^="#"]')) jumping();
  });
  window.addEventListener('hashchange', jumping);
  window.addEventListener('popstate', jumping);
  window.addEventListener('scrollend', () => {
    if (navigating) {
      clearTimeout(timer);
      navigating = false;
      reset();
    }
  });
}
