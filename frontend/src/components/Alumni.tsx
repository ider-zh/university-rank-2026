import { useEffect, useRef, useState } from 'react';
import { Info } from 'lucide-react';
import type { Language } from '../lib/gaokao-copy';
import { localizedText, ui } from '../lib/i18n.mjs';
import { loadAlumni, loadSprite, shareOnLocaleChange, type PhotoRoster, type Roster } from '../lib/alumni';
import { Retry, useSite } from './Site';

type Props = { id:string; locale:Language };

export default function Alumni({ id, locale }:Props) {
  const site = useSite();
  const [roster,setRoster] = useState<Roster>();
  const [src,setSrc] = useState<string | null>();
  const [failed,setFailed] = useState(false);
  const [attempt,retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    async function load() {
      setFailed(false);
      setSrc(undefined);
      const data = await loadAlumni(site,id,signal);
      if (signal.aborted) return;
      setRoster(data);
      if (!data?.sprite) return;
      const image = await loadSprite(data.sprite,signal);
      if (!signal.aborted) {
        if (image === null) setRoster(undefined);
        else setSrc(image ?? null);
      }
    }
    void load().catch(() => {
      if (!signal.aborted) { setRoster(undefined); setFailed(true); }
    });
    return () => controller.abort();
  }, [site,id,attempt]);
  useEffect(() => {
    if (roster?.sprite && src) return shareOnLocaleChange(roster.sprite.url,src);
  }, [roster,src]);
  if (roster?.sprite === null) return <details open data-alumni className="border-t border-line py-9">
    <summary className="cursor-pointer py-2 text-lg font-semibold">{ui(locale,'alumni')}</summary>
    <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-3">
      {roster.people.map(person => {
        const label = localizedText(person.names,locale)!;
        return <li key={person.id} lang={label.lang} className="break-words">{label.text}</li>;
      })}
    </ul>
  </details>;
  return <>
    {roster && <People {...{roster,src,id,locale}} />}
    {(failed || src === null) && <Retry locale={locale} retry={() => retry(n => n+1)} />}
  </>;
}

function People({roster,src,id,locale}:Props & {roster:PhotoRoster; src?:string | null}) {
  const [expanded,setExpanded] = useState(false);
  const [active,setActive] = useState<{id:string; pinned:boolean}>();
  const current = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!active) return;
    const outside = (event:Event) => {
      if (event.target instanceof Node && !current.current?.contains(event.target)) setActive(undefined);
    };
    const escape = (event:KeyboardEvent) => {
      if (event.key === 'Escape') setActive(undefined);
    };
    document.addEventListener('pointerdown',outside);
    document.addEventListener('keydown',escape);
    return () => {
      document.removeEventListener('pointerdown',outside);
      document.removeEventListener('keydown',escape);
    };
  }, [active]);
  const count = roster.people.length;
  return <details open data-alumni className="border-t border-line py-9"
    onToggle={event => { if (!event.currentTarget.open) setActive(undefined); }}>
    <summary className="cursor-pointer py-2 text-lg font-semibold">{ui(locale,'alumni')}</summary>
    <div className="alumni-grid my-5" id="alumni-grid" data-expanded={expanded}>
      {roster.people.map(person => {
        const label = localizedText(person.names,locale)!;
        const bio = person.descriptions[locale];
        const open = active?.id === person.id;
        const preview = () => { if (!open) setActive({id:person.id,pinned:false}); };
        const nameId = 'name-'+person.id;
        const bioId = 'bio-'+person.id;
        return <article key={person.id} ref={open ? current : null} className="alumni-card"
          onPointerEnter={event => { if (event.pointerType === 'mouse') preview(); }}
          onPointerLeave={event => {
            if (open && !active.pinned && !event.currentTarget.querySelector(':focus-visible')) setActive(undefined);
          }}
          onFocus={preview}
          onBlur={event => { if (open && !event.currentTarget.contains(event.relatedTarget)) setActive(undefined); }}>
          <button type="button" className="portrait" aria-expanded={open}
            aria-labelledby={nameId} aria-describedby={bioId} aria-controls={bioId}
            onClick={() => setActive(open && active.pinned ? undefined : {id:person.id,pinned:true})}>
            <span className="alumni-crop">
              {src ? <img src={src} alt={bio} width={roster.sprite.width} height={roster.sprite.height}
                style={{left:-person.rect.x,top:-person.rect.y}} /> :
                <span aria-hidden="true" className="display text-4xl">{Array.from(label.text)[0]}</span>}
              <Info aria-hidden="true" size={12} strokeWidth={2} className="absolute bottom-1 right-1 rounded-full bg-ink/40 text-white/90" />
            </span>
            <span id={bioId} hidden={!open} className="alumni-bio">{bio}</span>
          </button>
          <a id={nameId} lang={label.lang} href={'https://www.wikidata.org/wiki/'+person.id}
            target="_blank" rel="noreferrer">{label.text}</a>
        </article>;
      })}
    </div>
    {count > 4 && <button type="button" className="mb-5 w-full border-y border-line py-3 text-sm font-medium md:hidden"
      aria-controls="alumni-grid" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? ui(locale,'alumniLess') : ui(locale,'alumniAll',{count})}
    </button>}
    <a className="text-xs underline underline-offset-4" href={'/'+locale+'/image-credits/#alumni-'+id}>{ui(locale,'credits')}</a>
  </details>;
}
