import { useEffect, useState } from 'react';
import { captionFor, cleanTitle } from '../../contracts/campus.mjs';
import { originalFor } from '../lib/original-photo.mjs';
import { baseAlbum, liveAlbum, type Photo } from '../lib/album';
import { localizedText, ui } from '../lib/i18n.mjs';
import type { Language } from '../lib/gaokao-copy';
import type { MediaManifest } from '../lib/catalog-types';
import { asset, qid, read } from '../lib/site';
import { alumniCredits, type AlumniCredit } from '../lib/alumni';
import SiteProvider, { useSite, Loading, Retry } from './Site';

type Credits = {
  names:Record<string,Partial<Record<Language,string>>>;
  media:MediaManifest;
  news:{source:string; credit:string; license:string}[];
  campusIds:string[];
  alumni?:AlumniCredit[];
  articles:Record<string,{en:string|null;zh:string|null}>;
};
type Props = {locale:Language};

function link(url:string|null) {
  return url && /^https?:\/\/[^/]/i.test(url) ? url : undefined;
}

function AlbumCredits({id,locale,anchor}:Props & {id:string;anchor:string}) {
  const site = useSite();
  const [photos,setPhotos] = useState<(Photo & {original?:string})[]>();
  const [failed,setFailed] = useState(false);
  const [attempt,retry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const {signal} = controller;
    async function update() {
      setFailed(false);
      const base = await baseAlbum(site,id,signal);
      const {album,delta} = await liveAlbum(site,id,base,signal).catch(() => ({album:base,delta:null}));
      const rows = await Promise.all((album?.photos ?? []).map(async photo => ({
        ...photo, original:delta && photo.streamed ? await originalFor(delta, photo) : undefined,
      })));
      if (!signal.aborted) setPhotos(rows);
    }
    let pending = false;
    const refresh = () => {
      if (pending) return;
      pending = true;
      void update().catch(() => { if (!signal.aborted) setFailed(true); })
        .finally(() => { pending = false; });
    };
    refresh();
    window.addEventListener('unirank:refresh', refresh, {signal});
    return () => controller.abort();
  }, [site, id, attempt]);
  useEffect(() => {
    if (photos) document.getElementById(anchor)?.scrollIntoView();
  }, [!!photos, anchor]);
  if (failed) return <Retry locale={locale} retry={() => retry(n=>n+1)} />;
  if (!photos) return <Loading locale={locale} />;
  return <ol className="mt-3 divide-y divide-line border-y border-line">
    {photos.map((photo,index) => photo.credits.map((credit,i) =>
      <li key={photo.hash+i} data-photo={photo.hash} id={[id,index,i].join('-')}
        className="grid scroll-mt-6 gap-2 py-5 md:grid-cols-[1fr_2fr] text-sm leading-7 wrap-anywhere">
        <div>{captionFor(photo,locale==='zh'?0:locale==='ja'?2:1)} · #{index+1}</div>
        <div>
          <a className="underline" href={link(credit.source)}>{cleanTitle(credit.title)}</a> · {credit.author} ·{' '}
          <a className="underline" href={link(credit.licenseUrl)}>{credit.license}</a> ·{' '}
          <a className="underline" href={photo.url}>WebP</a>
          {photo.original && <a className="ml-2 underline" href={photo.original} rel="noreferrer">Flickr</a>}
        </div>
      </li>))}
  </ol>;
}

function List({locale}:Props) {
  const site = useSite();
  const [data,setData] = useState<Credits>();
  const [failed,setFailed] = useState(false);
  const [attempt,retry] = useState(0);
  const [anchor,setAnchor] = useState(() => location.hash.slice(1));
  useEffect(() => {
    const controller = new AbortController();
    setFailed(false);
    read<Credits>(site,'credits',controller.signal).then(value => {
      if (value.media.release !== site.release || !value.names || !value.articles || !Array.isArray(value.news) ||
        !Array.isArray(value.campusIds) || !value.campusIds.every(id => qid.test(id))) throw Error('Invalid credits');
      for (const media of Object.values(value.media.universities)) {
        for (const item of [media.logo,media.hero]) if (item) item.url = asset(site,item.url);
      }
      if (!controller.signal.aborted) setData(value);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [site, attempt]);
  useEffect(() => {
    const change = () => setAnchor(location.hash.slice(1));
    window.addEventListener('hashchange',change);
    return () => window.removeEventListener('hashchange',change);
  }, []);
  useEffect(() => {
    if (data && anchor) document.getElementById(anchor)?.scrollIntoView();
  }, [data,anchor]);
  if (failed) return <Retry locale={locale} retry={() => retry(n=>n+1)} />;
  if (!data) return <Loading locale={locale} />;
  const name = (id:string) => {
    const item = localizedText(data.names[id],locale);
    return item && <span lang={item.lang}>{item.text}</span>;
  };
  const entries = Object.entries(data.media.universities).flatMap(([id,media]) =>
    (['logo','hero'] as const).flatMap(kind => {
      const item = media[kind];
      return item ? [{id,kind,item}] : [];
    }));
  const selected = anchor.match(/^(Q[1-9]\d*)(?:-\d+-\d+)?$/)?.[1];
  const albums = new Set(data.campusIds);
  if (selected && Object.hasOwn(data.names, selected)) albums.add(selected);
  const creditText = (text:string) => text.replace(/\bfile\s*:\s*/gi,'');
  const alumni = alumniCredits(data.alumni ?? [],site.alumniIds);
  const school = anchor.match(/^alumni-(Q[1-9]\d*)$/)?.[1];
  return <>
    <p className="mb-6 text-sm text-muted">{ui(locale,'photos',{count:entries.length.toLocaleString(locale)})}</p>
    {data.news.length > 0 && <section className="mb-6 text-sm leading-7">
      <h2 className="font-semibold">{ui(locale,'newsImages')}</h2>
      {data.news.map(row => <a key={row.source} href={link(row.source)} className="block underline">{row.credit} · {row.license}</a>)}
    </section>}
    <section id="campus" className="mb-8 scroll-mt-6">
      <h2 className="text-lg font-semibold">{ui(locale,'campus')}</h2>
      <ul className="my-4 grid gap-2 sm:grid-cols-3">
        {[...albums].map(id => <li key={id}><a className="underline" href={'#'+id}>{name(id)}</a></li>)}
      </ul>
      {selected && albums.has(selected) && <div>
        <h3 id={selected} className="scroll-mt-6 font-medium">{name(selected)}</h3>
        <AlbumCredits key={selected} {...{id:selected,locale,anchor}} />
      </div>}
    </section>
    {alumni.size > 0 && <section className="mb-8">
      <h2 className="text-lg font-semibold">{ui(locale,'alumniCredits')}</h2>
      <ul className="my-4 grid gap-2 sm:grid-cols-3">
        {[...alumni.keys()].map(id => <li key={id}><a className="underline" href={'#alumni-'+id}>{name(id)}</a></li>)}
      </ul>
      {school && alumni.has(school) && <div id={anchor} className="scroll-mt-6">
        <h3 className="font-medium">{name(school)}</h3>
        <ol className="mt-3 divide-y divide-line border-y border-line">
          {alumni.get(school)?.map(row => {
            const person = localizedText(row.names,locale)!;
            return <li key={row.creditId} className="grid gap-2 py-5 text-sm leading-7 wrap-anywhere md:grid-cols-[1fr_2fr]">
              <span lang={person.lang}>{person.text}</span>
              <div>
                <a className="underline" href={row.sourceUrl}>{cleanTitle(row.title)}</a> · {row.author} ·{' '}
                <a className="underline" href={row.licenseUrl}>{row.license}</a>
                <p>{ui(locale,'alumniEdits')}</p>
              </div>
            </li>;
          })}
        </ol>
      </div>}
    </section>}
    <div className="divide-y divide-line border-y border-line">
      {entries.map(({id,kind,item}) => <section key={id+kind} id={id+'-'+kind}
        className="grid scroll-mt-6 gap-4 py-6 md:grid-cols-[1fr_2fr]">
        <div><h2 className="font-semibold">{name(id)}</h2><p className="mt-1 text-sm">{ui(locale,kind)}</p></div>
        <div className="min-w-0 text-sm leading-7 wrap-anywhere">
          {item.artist && <p>{creditText(item.artist)}</p>}
          {item.attribution && item.attribution !== item.artist && <p>{creditText(item.attribution)}</p>}
          <a href={link(item.licenseUrl)} className="underline">{item.license}</a>
          <a href={link(item.sourcePage || item.sourceUrl)} className="mx-4 underline">{ui(locale,'original')} ↗</a>
          <a href={item.url} className="underline">{ui(locale,'photo')}</a>
        </div>
      </section>)}
    </div>
    <section className="mt-10 border-t border-line py-6 text-sm leading-7">
      <h2 className="font-semibold">{ui(locale,'article')}</h2>
      {ui(locale,'wiki')} · <a className="underline" href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>
      <ul className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {Object.entries(data.articles).map(([id,{zh,en}]) => (zh || en) && <li key={id}>{name(id)}
          {zh && <a className="ml-2 underline" href={link(zh)}>中文</a>}
          {en && <a className="ml-2 underline" href={link(en)}>English</a>}
        </li>)}
      </ul>
    </section>
  </>;
}

function Current({locale}:Props) {
  return <List key={useSite().version} locale={locale} />;
}

export default function ImageCredits({locale}:Props) {
  return <SiteProvider locale={locale}><Current locale={locale} /></SiteProvider>;
}
