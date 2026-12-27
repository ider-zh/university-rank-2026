import { personBio, schoolExtras } from '../lib/school-extras.mjs';

interface AlumniPayload {
  universityId: string;
  release: string;
  sprite: { url: string; width: number; height: number } | null;
  people: { id: string; names: { en: string; zh: string }; rect: { x: number; y: number; width: number; height: number } }[];
}

// After a touch activation Chromium can deliver both Space events to a
// focused summary without generating the click. Keep native Enter and touch
// handling and make a single Space release activate the same disclosure.
function bindBioSpace(toggle: HTMLElement) {
  let armed = false;
  const cancel = () => { armed = false; };
  toggle.addEventListener('keydown', event => {
    if (event.key !== ' ' || event.defaultPrevented || event.isComposing ||
        event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    if (!event.repeat) armed = true;
  });
  toggle.addEventListener('keyup', event => {
    if (event.key !== ' ' || !armed) return;
    cancel();
    if (event.defaultPrevented || event.isComposing || document.activeElement !== toggle) return;
    event.preventDefault();
    toggle.click();
  });
  toggle.addEventListener('blur', cancel);
  toggle.addEventListener('click', cancel);
}

export function bindAlumni(details: HTMLDetailsElement) {
  const controller = new AbortController();
  const status = details.querySelector<HTMLElement>('[data-status]')!;
  const grid = details.querySelector<HTMLElement>('[data-people]')!;
  const retry = details.querySelector<HTMLButtonElement>('[data-retry]')!;
  const locale = details.dataset.locale;
  const zh = locale === 'zh';
  const ja = locale === 'ja';
  const section = details.closest('section')!;
  const mobile = matchMedia('(max-width: 767px)');
  const more = details.querySelector<HTMLButtonElement>('[data-more-people]')!;
  let expanded = false;
  let limit = 0;
  function layout() {
    if (!grid.childElementCount || !grid.clientWidth) return;
    // Count the browser's resolved auto-fill tracks, including at narrow widths.
    const columns = getComputedStyle(grid).gridTemplateColumns.split(' ').length;
    limit = columns * 2;
    const overflow = mobile.matches && grid.childElementCount > limit;
    const cards = Array.from(grid.children) as HTMLElement[];
    if (more === document.activeElement && !overflow) cards[0].querySelector('a')?.focus({ preventScroll:true });
    more.hidden = !overflow;
    more.setAttribute('aria-expanded', String(expanded));
    more.textContent = expanded ? (zh ? '收起' : ja ? '折りたたむ' : 'Show fewer')
      : (zh ? '展开全部' : ja ? 'すべて表示' : 'Show all');
    if (overflow && !expanded && cards.slice(limit).some(card => card.contains(document.activeElement))) {
      more.focus({ preventScroll:true });
    }
    cards.forEach((card, i) => { card.hidden = overflow && !expanded && i >= limit; });
  }
  const resize = new ResizeObserver(layout);
  resize.observe(grid);
  mobile.addEventListener('change', () => {
    expanded = false;
    if (mobile.matches) details.open = true;
    layout();
  }, {signal:controller.signal});
  more.addEventListener('click', () => {
    expanded = !expanded;
    layout();
    if (expanded) {
      const next = grid.children[limit];
      next?.querySelector('a')?.focus({ preventScroll:true });
      next?.scrollIntoView({block:'nearest',behavior:'instant'});
    } else {
      if (more.getBoundingClientRect().top < 0) section.scrollIntoView({block:'start',behavior:'instant'});
      more.scrollIntoView({block:'nearest',behavior:'instant'});
    }
  }, {signal:controller.signal});
  let state: 'idle' | 'loading' | 'loaded' = 'idle';
  async function load() {
    if (state !== 'idle') return;
    state = 'loading';
    retry.hidden = true;
    status.textContent = zh ? '正在加载人物故事…' : ja ? '人物情報を読み込んでいます…' : 'Loading people…';
    try {
      const response = await fetch(details.dataset.url!, { signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]) });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data: AlumniPayload = await response.json();
      if (data.universityId !== details.dataset.school || data.release !== details.dataset.release || !Array.isArray(data.people)) throw new Error('Invalid alumni release');
      let imageAvailable = false;
      if (data.sprite) {
        const image = new Image();
        image.src = data.sprite.url;
        try {
          await Promise.race([image.decode(), new Promise((_, reject) => setTimeout(() => reject(new Error('Image timeout')), 15000))]);
          imageAvailable = true;
        } catch { /* Keep names and links usable when the image cannot load. */ }
      }
      if (controller.signal.aborted) return;
      const cards = data.people.map(person => {
        const card = document.createElement('article');
        card.className = 'alumni-card';
        const portrait = document.createElement('div');
        portrait.className = 'portrait';
        portrait.setAttribute('aria-hidden', 'true');
        if (data.sprite && imageAvailable) {
          portrait.style.backgroundImage = `url("${data.sprite.url}")`;
          portrait.style.backgroundSize = `${data.sprite.width}px ${data.sprite.height}px`;
          portrait.style.backgroundPosition = `-${person.rect.x}px -${person.rect.y}px`;
        } else {
          portrait.textContent = (zh ? person.names.zh : person.names.en).slice(0, 1);
          portrait.style.display = 'grid';
          portrait.style.placeItems = 'center';
          portrait.style.fontSize = '32px';
        }
        const name = document.createElement('a');
        name.href = `https://www.wikidata.org/wiki/${encodeURIComponent(person.id)}`;
        name.textContent = zh ? person.names.zh : person.names.en;
        name.target = '_blank';
        name.rel = 'noreferrer';
        card.append(portrait, name);
        return card;
      });
      grid.replaceChildren(...cards);
      status.textContent = '';
      section.hidden = !cards.length;
      if (cards.length) {
        section.dataset.schoolSection = details.querySelector<HTMLElement>('[data-alumni-title]')!.dataset.alumniTitle!;
        details.querySelectorAll('[data-total]').forEach(node => {
          node.textContent = zh ? cards.length + ' 人' : ja ? cards.length + ' 人' : '(' + cards.length + ')';
        });
        layout();
        // Names and portraits never wait for optional, separately reviewed notes.
        void schoolExtras(data.universityId).then(({ people }) => {
          if (controller.signal.aborted || !people.length) return;
          const label = zh ? '人物简介' : ja ? '人物紹介' : 'About';
          cards.forEach((card, i) => {
            const member = data.people[i];
            const bio = personBio(people, member, locale);
            if (!bio) return;
            const note = document.createElement('details');
            note.className = 'alumni-bio';
            const toggle = document.createElement('summary');
            toggle.dataset.bioToggle = '';
            bindBioSpace(toggle);
            toggle.textContent = label;
            toggle.setAttribute('aria-label', label + ' · ' + (zh ? member.names.zh : member.names.en));
            const text = document.createElement('p');
            text.textContent = bio;
            note.append(toggle, text);
            card.append(note);
          });
        });
      }
      state = 'loaded';
    } catch {
      if (controller.signal.aborted) return;
      status.textContent = '';
      retry.hidden = false;
      state = 'idle';
    }
  }
  if (details.open) void load();
  details.addEventListener('toggle', () => { if (details.open) void load(); }, {signal:controller.signal});
  retry.addEventListener('click', () => void load(), {signal:controller.signal});
  return () => { controller.abort(); resize.disconnect(); };
}
