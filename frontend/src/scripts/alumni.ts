import { read, asset, qid, type Site } from '../lib/site';
import { localizedText, ui } from '../lib/i18n.mjs';

interface AlumniPayload {
  release: string;
  universityId:string;
  sprite: { url: string; width: number; height: number } | null;
  people: { id: string; names: { en: string; zh: string }; description?: string; descriptionLanguage?:string; relationshipVerified?:boolean; rect: { x: number; y: number; width: number; height: number } }[];
}

export function bindAlumni(details: HTMLDetailsElement, site: Site, id:string) {
  const controller = new AbortController();
  const status = details.querySelector<HTMLElement>('[data-status]')!;
  const grid = details.querySelector<HTMLElement>('[data-people]')!;
  const retry = details.querySelector<HTMLButtonElement>('[data-retry]')!;
  const locale = details.dataset.locale;
  let state: 'idle' | 'loading' | 'loaded' = 'idle';
  async function load() {
    if (state !== 'idle') return;
    state = 'loading';
    retry.hidden = true;
    status.textContent = ui(locale,'loadingPeople');
    try {
      const data = await read<AlumniPayload>(site, 'universities/' + id + '/alumni', controller.signal);
      if (data.release !== site.sample || data.universityId !== id || !Array.isArray(data.people) ||
          !data.people.every(person => qid.test(person.id))) throw Error('Invalid alumni');
      if (!data.people.length) { details.hidden = true; return; }
      if (data.sprite) data.sprite.url = asset(site, data.sprite.url);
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
      const cards = data.people.flatMap(person => {
        const label = localizedText(person.names, locale);
        if (!label) return [];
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
          portrait.textContent = label.text.slice(0, 1);
          portrait.style.display = 'grid';
          portrait.style.placeItems = 'center';
          portrait.style.fontSize = '32px';
        }
        const name = document.createElement('a');
        name.href = `https://www.wikidata.org/wiki/${encodeURIComponent(person.id)}`;
        name.textContent = label.text;
        name.lang = label.lang;
        name.target = '_blank';
        name.rel = 'noreferrer';
        card.append(portrait, name);
        if (person.relationshipVerified && person.description && person.descriptionLanguage === locale) {
          const summary = document.createElement('p');
          summary.textContent = person.description;
          card.append(summary);
        }
        return [card];
      });
      grid.replaceChildren(...cards);
      status.textContent = '';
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
  retry.addEventListener('click', () => {
    window.dispatchEvent(new Event('unirank:retry'));
    void load();
  }, {signal:controller.signal});
  return () => controller.abort();
}
