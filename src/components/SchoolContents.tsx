import { ChevronDown, ListTree } from 'lucide-react';
import { useEffect, useState } from 'react';
import type { Language } from '../lib/gaokao-copy';

const labels = { zh: '本页目录', en: 'On this page', ja: 'ページ内目次' };
type Entry = { id: string; title: string };

// The static page hydrates each section separately. Both routes publish the
// same marker only when a section has something to show.
export default function SchoolContents({ locale }: { locale: Language }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [open, setOpen] = useState(false);
  const [hash, setHash] = useState('');
  useEffect(() => {
    const main = document.getElementById('main');
    if (!main) return;
    let previous = '';
    let pending = '';
    let frame = 0;
    const position = () => {
      if (!pending) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const target = document.getElementById(pending);
        if (!target?.matches('section[data-school-section]') || !main.contains(target)) return;
        // A late section (e.g. courses) can still change layout after a
        // reader focuses a button or link inside the deep-linked section.
        if (document.activeElement !== target && target.contains(document.activeElement)) {
          pending = '';
          return;
        }
        target.tabIndex = -1;
        if (document.activeElement !== target) target.focus({preventScroll:true});
        target.scrollIntoView({block:'start', behavior:'instant'});
      });
    };
    const read = () => {
      const rows = Array.from(main.querySelectorAll<HTMLElement>('section[id][data-school-section]'),
        node => ({ id: node.id, title: node.dataset.schoolSection! }));
      const signature = JSON.stringify(rows);
      if (signature === previous) return;
      previous = signature;
      setEntries(rows);
      position();
    };
    const route = () => {
      pending = location.hash.slice(1);
      setHash(pending);
      position();
    };
    // Keep late content above a deep link from moving it out of view. Once
    // the reader interacts, never pull them back to a previous fragment.
    const events = new AbortController();
    const stop = () => { pending = ''; cancelAnimationFrame(frame); };
    for (const event of ['wheel','touchstart','pointerdown','keydown']) {
      window.addEventListener(event, stop, {capture:true, passive:true, signal:events.signal});
    }
    window.addEventListener('hashchange', route, {signal:events.signal});
    const observer = new MutationObserver(read);
    observer.observe(main, {subtree:true, childList:true, attributeFilter:['data-school-section']});
    const size = new ResizeObserver(position);
    size.observe(main);
    read();
    route();
    return () => { stop(); events.abort(); observer.disconnect(); size.disconnect(); };
  }, []);
  if (entries.length < 4) return null;
  const title = labels[locale];
  return (
    <nav className="school-contents" aria-label={title} data-open={open}>
      <span className="hidden items-center gap-2 font-semibold md:flex">
        <ListTree size={18} aria-hidden="true" />{title}
      </span>
      <button type="button" className="flex min-h-12 w-full items-center gap-2 font-semibold md:hidden"
        aria-expanded={open} aria-controls="school-links" onClick={() => setOpen(!open)}>
        <ListTree size={18} aria-hidden="true" />{title}
        <ChevronDown size={16} className={open ? 'ml-auto rotate-180' : 'ml-auto'} aria-hidden="true" />
      </button>
      <ol id="school-links">
        {entries.map(({id,title}) => (
          <li key={id}>
            <a href={'#' + id} aria-current={hash === id ? 'location' : undefined}
              onClick={event => {
                if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
                setOpen(false);
                const target = document.getElementById(id);
                if (target) {
                  target.tabIndex = -1;
                  target.focus({preventScroll:true});
                }
              }}>{title}</a>
          </li>
        ))}
      </ol>
    </nav>
  );
}
