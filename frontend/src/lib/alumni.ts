import { languages, type Language } from './gaokao-copy';
import { asset, https, optional, qid, type Site } from './site';
import { localizedText, ui } from './i18n.mjs';

type Alumnus = {
  id:string;
  names:Partial<Record<Language,string>>;
  relationshipVerified:true;
};
type Person = Alumnus & {
  descriptions:Record<Language,string>;
  rect:{x:number;y:number;width:number;height:number};
  creditId:string;
};
export type PhotoRoster = {
  release:string;
  universityId:string;
  sprite:{url:string;width:number;height:number};
  people:Person[];
};
export type Roster = PhotoRoster | {
  release:string;
  universityId:string;
  sprite:null;
  people:Alumnus[];
};
export type AlumniCredit = Pick<Person,'names'|'creditId'> & {
  universityId:string; personId:string; title:string; sourceUrl:string;
  author:string; license:string; licenseUrl:string; modifications:string;
};
const text = (value:unknown) => typeof value === 'string' && !!value.trim();
const creditId = (value:string) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);

export function alumniCredits(rows:AlumniCredit[], ids:string[]) {
  const groups = new Map<string,AlumniCredit[]>();
  const schools = new Set(ids);
  if (!Array.isArray(rows)) return groups;
  for (const row of rows) {
    if (!schools.has(row?.universityId)) continue;
    const group = groups.get(row.universityId) ?? [];
    if (!qid.test(row.personId) || !localizedText(row.names,'en') || !creditId(row.creditId) ||
        ![row.title,row.author,row.license].every(text) || row.modifications !== ui('en','alumniEdits') ||
        !https(row.sourceUrl) || !row.sourceUrl.startsWith('https://commons.wikimedia.org/wiki/File:') ||
        !https(row.licenseUrl) || !(row.licenseUrl.startsWith('https://creativecommons.org/') ||
          (row.license === 'Public domain' && row.licenseUrl === row.sourceUrl+'#Licensing')) || group.length >= 16 ||
        group.some(item => item.personId === row.personId || item.creditId === row.creditId)) {
      groups.delete(row.universityId);
      schools.delete(row.universityId);
      continue;
    }
    group.push(row);
    groups.set(row.universityId,group);
  }
  return groups;
}

export async function loadAlumni(site:Site,id:string,signal:AbortSignal):Promise<Roster | undefined> {
  const data = await optional<Roster>(site,'universities/'+id+'/alumni',signal);
  if (!data || data.release !== site.release || data.universityId !== id) return;
  const {people,sprite} = data;
  if (!Array.isArray(people) || !people.length || people.length > 16 ||
      !people.every(p => p?.relationshipVerified === true && typeof p.id === 'string' && qid.test(p.id) &&
        localizedText(p.names,'en')) || new Set(people.map(p => p.id)).size !== people.length) return;
  if (data.sprite === null) {
    if (people.every(p => Object.keys(p).length === 3)) return data;
    return;
  }
  if (sprite?.width !== 480 || sprite.height !== 150*Math.ceil(people.length/4) ||
      !new RegExp('^/api/v1/site/'+site.version+'/media/alumni/'+id+'/[0-9a-f]{64}\\.webp$').test(sprite.url)) return;
  if (!data.people.every((p,i) => creditId(p.creditId) && languages.every(lang => text(p.descriptions?.[lang])) &&
      p.rect?.width === 120 && p.rect.height === 150 && p.rect.x === i%4*120 && p.rect.y === Math.floor(i/4)*150) ||
      new Set(data.people.map(p => p.creditId)).size !== people.length) return;
  return {...data,sprite:{...sprite,url:asset(site,sprite.url)}};
}

// Locale links navigate to a new document. Pass one image to that tab only.
const transferKey = 'unirank:alumni-locale';
const transferLifetime = 60000;
export function shareOnLocaleChange(url:string,src:string) {
  const send = (event:MouseEvent) => {
    const link = event.target instanceof Element && event.target.closest('a[data-locale-switch]');
    if (!(link instanceof HTMLAnchorElement) || link.origin !== location.origin || event.defaultPrevented ||
        event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    try {
      sessionStorage.setItem(transferKey,JSON.stringify({url,src,destination:link.href,expires:Date.now()+transferLifetime}));
      window.setTimeout(() => sessionStorage.removeItem(transferKey),transferLifetime);
    } catch { /* Navigation can also continue without storage. */ }
  };
  window.addEventListener('click',send);
  return () => window.removeEventListener('click',send);
}

function takeTransfer():{url:string;src:string} | undefined {
  try {
    const entry = sessionStorage.getItem(transferKey);
    sessionStorage.removeItem(transferKey);
    if (!entry) return;
    const item = JSON.parse(entry);
    if (item?.destination === location.href && item.expires > Date.now() && typeof item.url === 'string' &&
        typeof item.src === 'string' && item.src.startsWith('data:image/webp;base64,')) return item;
  } catch { /* Storage may be disabled. */ }
}
let transfer = takeTransfer();
if (transfer) window.setTimeout(() => { transfer = undefined; },transferLifetime);

async function transferredImage(url:string) {
  const item = transfer;
  transfer = undefined;
  if (item?.url !== url || !crypto.subtle) return;
  try {
    const bytes = Uint8Array.from(atob(item.src.split(',')[1]),c => c.charCodeAt(0));
    const digest = await crypto.subtle.digest('SHA-256',bytes);
    const hash = Array.from(new Uint8Array(digest),n => n.toString(16).padStart(2,'0')).join('');
    if (url.endsWith('/'+hash+'.webp')) return item.src;
  } catch { /* Discard an invalid handoff and fetch the authorized sprite. */ }
}

export async function loadSprite({url,width,height}:PhotoRoster['sprite'],signal:AbortSignal) {
  const timeout = AbortSignal.any([signal,AbortSignal.timeout(15000)]);
  try {
    const transferred = await transferredImage(url);
    timeout.throwIfAborted();
    if (transferred) return transferred;
    const response = await fetch(url,{signal:timeout,credentials:'omit',redirect:'error',cache:'no-store'});
    timeout.throwIfAborted();
    if (response.status === 409) {
      window.dispatchEvent(new CustomEvent('unirank:expired',{detail:url}));
      return null;
    }
    if (response.status === 404 || response.status === 410) return null;
    if (!response.ok) return;
    const blob = await response.blob();
    if (blob.type !== 'image/webp' || blob.size > 2097152) return;
    // School pages allow data: images. All crops share one in-memory WebP.
    const src = await new Promise<string>((resolve,reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
    timeout.throwIfAborted();
    const image = new Image();
    image.src = src;
    await image.decode();
    if (image.naturalWidth === width && image.naturalHeight === height) return src;
  } catch {
    // Keep the text controls available when the picture cannot be decoded.
  }
}
