import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUpRight, ChevronDown, ListVideo, Play, X } from 'lucide-react';
import { api } from '../lib/site';
import type { Language } from '../lib/gaokao-copy';
import { accounts, videos, duration, nextExpiry, ownedBy, universityArticles, selectedPosts,
  type Account, type Article, type PickLink, type Platform, type Video } from '../lib/school-media';

type Props = { id: string; locale: Language; owners: Account[] };
const articleLabels = {
  zh: ['校方文章','查看校方原文','校方推荐 4 期'],
  en: ['University article','Read original post','4 university picks'],
  ja: ['大学公式記事','公式記事を読む','大学推薦の4本'],
};
const labels = {
  zh: { social: '学校官方账号', videos: '学校视频', series: '系列', episodes: '选集', close: '关闭', open: '前往', loading: '正在载入选集' },
  en: { social: 'Official accounts', videos: 'University videos', series: 'Series', episodes: 'Episodes', close: 'Close', open: 'Open on', loading: 'Loading episodes' },
  ja: { social: '大学公式アカウント', videos: '大学の動画', series: 'シリーズ', episodes: 'エピソード', close: '閉じる', open: 'で見る', loading: 'エピソードを読み込み中' },
};
const names = { youtube:'YouTube', bilibili:'Bilibili', facebook:'Facebook', instagram:'Instagram', x:'X', weibo:'Weibo' };
const brand = (p: Platform, locale: Language) => locale === 'zh' && p === 'weibo' ? '微博' :
  locale === 'zh' && p === 'bilibili' ? '哔哩哔哩' : names[p];

function Icon({platform}: {platform: Platform}) {
  const shapes = {
    youtube: <path fillRule="evenodd" d="M1 12Q1 5 4 5Q12 4 20 5Q23 5 23 12Q23 19 20 19Q12 20 4 19Q1 19 1 12M10 8V16L16 12Z"/>,
    bilibili: <path fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" d="M6 2L10 6M18 2L14 6M5 6H19Q22 6 22 9V18Q22 21 19 21H5Q2 21 2 18V9Q2 6 5 6M8 12V15M16 12V15"/>,
    facebook: <path d="M14 22V13H17L17.5 9.5H14V7Q14 5 16 5H18V2Q11 1 10 6V9.5H7V13H10V22Z"/>,
    instagram: <g><rect x="2" y="2" width="20" height="20" rx="6" fill="none" stroke="currentColor" strokeWidth="2"/><circle cx="12" cy="12" r="4.5" fill="none" stroke="currentColor" strokeWidth="2"/><circle cx="18" cy="6" r="1.4"/></g>,
    x: <path fillRule="evenodd" d="M2 3H8L13 10L19 3H22L14 11.5L22 21H16L10.6 14L4.5 21H2L9.5 12.5ZM5.5 4.7L16.8 19.3H18.5L7.2 4.7Z"/>,
    weibo: <g><path fillRule="evenodd" d="M1 15Q1 11 7 6Q13 2 11 8Q18 5 17 11Q23 13 17 19Q13 22 6 21Q1 20 1 15M4 16C4 22 17 20 17 14C17 9 4 11 4 16M7 16C7 12 13 12 13 15C13 19 7 20 7 16M8 16A1 1 0 1 0 10 16A1 1 0 1 0 8 16"/><path d="M15 3Q22 2 22 10M16 6Q19 6 19 9" stroke="currentColor" fill="none" strokeWidth="2"/></g>,
  };
  return <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">{shapes[platform]}</svg>;
}

type MediaState = {data:unknown;articles:Article[];picks:PickLink[]};
function useMedia(id: string, path: string, locale?: Language, series?:Article) {
  const [state, setState] = useState<MediaState>({data:undefined,articles:[],picks:[]});
  useEffect(() => {
    let request: AbortController;
    let expiry: number | undefined;
    async function refresh() {
      request?.abort();
      request = new AbortController();
      const {signal} = request;
      try {
        const response = await fetch(api + '/api/v1/universities/' + id + '/' + path, {
          signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]), credentials:'omit', redirect:'error', cache:'no-store',
        });
        const result = response.ok ? await response.json() : null;
        const articles = locale && !series ? await universityArticles(result,id,locale).catch(()=>[]) : [];
        const picks = locale && series ? await selectedPosts(result,id,series,locale) : [];
        if (signal.aborted) return;
        setState({data:result,articles,picks});
        window.clearTimeout(expiry);
        const delay = nextExpiry(result);
        if (delay!==undefined) expiry=window.setTimeout(()=>{
          setState({data:null,articles:[],picks:[]});
          void refresh();
        },Math.min(delay,2147483647));
      } catch {
        if (!signal.aborted) setState({data:null,articles:[],picks:[]});
      }
    }
    void refresh();
    window.addEventListener('unirank:refresh', refresh);
    return () => {
      request.abort();
      window.clearTimeout(expiry);
      window.removeEventListener('unirank:refresh', refresh);
    };
  }, [id,path,locale,series]);
  return state;
}

export function useAccounts(id: string) {
  return accounts(useMedia(id,'social').data,id);
}

export function SocialAccounts({list,locale}: {list:Account[];locale:Language}) {
  const [active,setActive] = useState<Platform>();
  const [hover,setHover] = useState<Platform>();
  const shown = active ?? hover;
  if (!list.length) return null;
  return <nav aria-label={labels[locale].social} className="mt-6 flex flex-wrap gap-2 text-sm" data-social
    onMouseLeave={()=>setHover(undefined)} onBlur={event=>{
      if (!event.currentTarget.contains(event.relatedTarget)) setActive(undefined);
    }} onKeyDown={event=>{
      if (event.key === 'Escape') {
        event.currentTarget.querySelector<HTMLButtonElement>('[aria-expanded="true"]')?.focus();
        setActive(undefined);
        setHover(undefined);
      }
    }}>
    {[...new Set(list.map(a=>a.platform))].map(p=>
      <div key={p} className="flex max-w-full flex-wrap items-center rounded-2xl border border-white/40 bg-ink/70"
        onMouseEnter={()=>setHover(p)}>
        <button type="button" aria-expanded={shown===p}
          onClick={()=>{setHover(undefined);setActive(active===p ? undefined : p);}}
          className="flex min-h-11 items-center gap-2 rounded-2xl px-3 font-medium focus-visible:outline-white aria-expanded:bg-white aria-expanded:text-ink">
          <Icon platform={p}/>{brand(p,locale)}<ChevronDown size={14} aria-hidden="true"/>
        </button>
        {shown===p && list.filter(a=>a.platform===p).map(a=>
          <a key={a.account_id} href={a.url} target="_blank" rel="noopener noreferrer"
            className="flex min-h-11 max-w-full items-center gap-1 px-3 underline-offset-4 hover:underline focus-visible:outline-white">
            <bdi className="wrap-anywhere">{a.name}</bdi><ArrowUpRight size={16} className="shrink-0" aria-hidden="true"/>
          </a>)}
      </div>)}
  </nav>;
}

function Title({video,locale}: {video:PickLink;locale:Language}) {
  return <span className="block wrap-anywhere">
    {video.translation && <span className="block" lang={locale}>{video.translation}</span>}
    <span dir="auto" lang={video.language} className={video.translation?'block text-sm font-normal text-muted':''}>{video.title}</span>
  </span>;
}

function Cover({video,locale}: {video:Video;locale:Language}) {
  const [failed,setFailed] = useState<string>();
  return <span className="relative mb-3 grid aspect-video place-items-center overflow-hidden bg-ink text-white">
    {video.image && failed !== video.image && <img src={video.image} alt="" loading="lazy" referrerPolicy="no-referrer"
      className="absolute inset-0 h-full w-full object-cover" onError={()=>setFailed(video.image)}/>}
    <span className="relative rounded-full bg-black/70 p-3 group-hover:bg-accent">
      {video.externalOnly?<ArrowUpRight aria-hidden="true"/>:video.kind==='series'?<ListVideo aria-hidden="true"/>:<Play fill="currentColor" aria-hidden="true"/>}
    </span>
    {video.kind==='series' && <span className="absolute top-2 left-2 bg-ink/90 px-2 py-1 text-xs font-semibold">
      {labels[locale].series}{video.count && ' · '+video.count}
    </span>}
    {video.duration && <span className="absolute right-2 bottom-2 bg-black/80 px-1.5 py-0.5 text-xs tabular-nums">{duration(video.duration)}</span>}
  </span>;
}

function Player({video, locale}: {video:Video;locale:Language}) {
  const [failed,setFailed] = useState(false);
  const watch = useCallback((element: HTMLIFrameElement | null)=>{
    if (!element) return;
    const fail = ()=>setFailed(true);
    const timer = window.setTimeout(fail,12000);
    const loaded = ()=>window.clearTimeout(timer);
    element.addEventListener('load',loaded);
    element.addEventListener('error',fail);
    return ()=>{
      loaded();
      element.removeEventListener('load',loaded);
      element.removeEventListener('error',fail);
    };
  },[]);
  const platform = brand(video.platform,locale);
  const open = labels[locale].open;
  return <>
    {video.player && !failed && <iframe title={video.title} src={video.player} allowFullScreen
      className="aspect-video w-full bg-ink" referrerPolicy="strict-origin-when-cross-origin"
      ref={watch}/>}
    <a className="inline-flex min-h-11 items-center gap-1 font-semibold text-accent hover:underline"
      href={video.url} target="_blank" rel="noopener noreferrer">
      {locale==='ja'?platform+open:open+' '+platform}<ArrowUpRight size={16} aria-hidden="true"/>
    </a>
  </>;
}

function Series({id,locale,video,owners}: Props & {video:Video}) {
  const {data} = useMedia(id,'video-series/'+video.id);
  const episodes = videos(data,id,locale,api,owners,video);
  const [choice,setChoice] = useState('');
  const key = (v:Video)=>[v.id,v.part,v.cid].join('/');
  const current = episodes.find(v=>key(v)===choice) ?? episodes[0];
  if (data===undefined) return <p role="status">{labels[locale].loading}</p>;
  if (!current) return <Player video={video} locale={locale}/>;
  return <>
    <Player key={key(current)} video={current} locale={locale}/>
    <details open>
      <summary className="border-t border-line py-3 font-semibold">{labels[locale].episodes} · {episodes.length}</summary>
      <ol className="max-h-56 overflow-y-auto">
        {episodes.map(v=><li key={key(v)}>
          <button type="button" onClick={()=>setChoice(key(v))} aria-current={v===current}
            className="flex min-h-12 w-full items-center gap-3 px-3 py-2 text-left hover:bg-black/5 focus-visible:-outline-offset-3 aria-current:bg-ink aria-current:text-white">
            {v.part && <span>P{v.part}</span>}<Title video={v} locale={locale}/>
            {v.duration && <span className="ml-auto text-sm tabular-nums">{duration(v.duration)}</span>}
          </button>
        </li>)}
      </ol>
    </details>
  </>;
}

function Viewer({video,id,locale,close,owners}: Props & {video: Video;close:()=>void}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const dialog = ref.current!;
    dialog.showModal();
    return ()=>dialog.close();
  },[]);
  return <dialog ref={ref} aria-labelledby="video-title" onClose={close}
    className="m-auto max-h-[92dvh] w-[min(94vw,840px)] overscroll-contain bg-paper p-4 text-ink backdrop:bg-ink/80 md:p-6">
    <div className="mb-3 flex items-start justify-between gap-4">
      <h3 id="video-title" className="display pt-2 text-xl font-semibold"><Title video={video} locale={locale}/></h3>
      <button type="button" aria-label={labels[locale].close} className="grid size-11 shrink-0 place-items-center hover:bg-black/5"
        onClick={()=>ref.current?.close()}><X aria-hidden="true"/></button>
    </div>
    {video.kind==='series'?<Series id={id} locale={locale} video={video} owners={owners}/>:<Player video={video} locale={locale}/>}
  </dialog>;
}

function UniversityPicks({id,locale,article}: {id:string;locale:Language;article:Article}) {
  const {picks}=useMedia(id,'video-series/'+article.id,locale,article);
  if (!picks.length) return null;
  return <details className="mt-1" onKeyDown={event=>{
    if (event.key==='Escape' && event.currentTarget.open) {
      event.currentTarget.open=false;
      event.currentTarget.querySelector('summary')?.focus();
    }
  }}>
    <summary className="w-fit py-3 font-semibold">{articleLabels[locale][2]}</summary>
    <ol className="divide-y divide-line border-y border-line">
      {picks.map(p=><li key={p.id}>
        <a className="flex min-h-12 items-center justify-between gap-4 py-3 hover:text-accent hover:underline"
          href={p.url} target="_blank" rel="noopener noreferrer">
          <Title video={p} locale={locale}/><ArrowUpRight className="shrink-0" size={18} aria-hidden="true"/>
        </a>
      </li>)}
    </ol>
  </details>;
}

export function SchoolVideos({id,locale,owners}: Props) {
  const {data,articles} = useMedia(id,'videos',locale);
  const all = videos(data,id,locale,api,owners);
  const list = all.slice(0,4);
  const posts = articles.filter(a=>ownedBy(owners,a.platform,a.accountId) &&
    !all.some(v=>v.platform===a.platform && v.kind===a.kind && v.id===a.id));
  const [heading,read] = articleLabels[locale];
  const [selected,select] = useState('');
  const key = (v:Video)=>[v.platform,v.kind,v.id,v.part,v.cid].join('/');
  const active = list.find(v=>!v.externalOnly && key(v)===selected);
  useEffect(()=>{if (!active) select('');},[active]);
  if (!list.length && !posts.length) return null;
  const dates = new Intl.DateTimeFormat(locale,{dateStyle:'medium',timeZone:'UTC'});
  return <>
  {!!list.length && <section id="videos" aria-labelledby="videos-title" className="border-t border-line py-9">
    <h2 id="videos-title" className="mb-5 border-b-2 border-ink pb-4 text-lg font-semibold">{labels[locale].videos}</h2>
    <ul className="grid gap-x-5 gap-y-8 sm:grid-cols-2 lg:grid-cols-4">
      {list.map(v=>{
        const card = <>
          <Cover video={v} locale={locale}/>
          <span className="mb-2 flex flex-wrap items-center justify-between gap-1 text-xs text-muted">
            <span className="flex items-center gap-1 font-semibold text-accent"><Icon platform={v.platform}/>{brand(v.platform,locale)}</span>
            {v.published && <time dateTime={v.published}>{dates.format(new Date(v.published))}</time>}
          </span>
          <span className="display block text-lg leading-snug font-semibold group-hover:text-accent">
            <Title video={v} locale={locale}/>
          </span>
        </>;
        return <li key={key(v)} className="min-w-0">
          {v.externalOnly ?
            <a className="group block" href={v.url} target="_blank" rel="noopener noreferrer">{card}</a> :
            <button type="button" className="group w-full text-left" aria-haspopup="dialog" onClick={()=>select(key(v))}>{card}</button>}
        </li>;
      })}
    </ul>
    {active && <Viewer key={selected} id={id} locale={locale} video={active} owners={owners} close={()=>select('')}/>}
  </section>}
  {!!posts.length && <section id="university-articles" aria-labelledby="article-heading" className="border-t border-line py-9">
    <h2 id="article-heading" className="mb-4 border-b-2 border-ink pb-4 text-lg font-semibold">{heading}</h2>
    {posts.map(post=><article key={post.url} className="border-line py-2 not-first:border-t">
    <a href={post.url} target="_blank" rel="noopener noreferrer"
      className="group grid items-center gap-3 py-2 sm:grid-cols-[1fr_auto] sm:gap-8">
      <span className="min-w-0">
        <time dateTime={post.date} className="text-sm text-muted tabular-nums">{dates.format(new Date(post.date))}</time>
        <span className="display mt-1 block text-xl leading-snug font-semibold group-hover:text-accent">
          <Title video={post} locale={locale}/>
        </span>
      </span>
      <span className="inline-flex min-h-11 items-center gap-2 font-semibold text-accent group-hover:underline">
        {read}<ArrowUpRight size={18} aria-hidden="true"/>
      </span>
    </a>
    {post.kind==='series' && <UniversityPicks id={id} locale={locale} article={post}/>}
    </article>)}
  </section>}
  </>;
}
