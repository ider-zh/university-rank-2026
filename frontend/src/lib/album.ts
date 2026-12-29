import { mergeCampusUpdates, validManifest } from '../../contracts/campus.mjs';
import { asset, campusBase, optional, type Site } from './site';

type Credit = { title:string; author:string; license:string; licenseUrl:string; source:string };
export type Photo = {
  streamed?: boolean; hash:string; width:number; height:number; url:string;
  caption:(string|null)[]; credits:Credit[];
};
export type Album = { release:string; id:string; photos:Photo[] };

export async function baseAlbum(site:Site, id:string, signal:AbortSignal) {
  const album = await optional<Album>(site, 'universities/' + id + '/campus', signal);
  if (!album) return null;
  const base = '/api/v1/site/' + site.version;
  const photos = album.photos.map(photo => {
    if (!photo.url.startsWith(base + '/')) throw Error('Unexpected photo version');
    return {...photo, url:photo.url.slice(base.length)};
  });
  if (!validManifest({...album, photos}, id, site.release)) throw Error('Invalid album');
  return {...album, photos:album.photos.map(photo => ({ ...photo, url:asset(site,photo.url) }))};
}

export async function liveAlbum(site:Site, id:string, base:Album|null, signal:AbortSignal) {
  const response = await fetch(campusBase + '/api/campus/v1/updates/' + id, {
    credentials:'omit', cache:'no-store', redirect:'error', signal:AbortSignal.any([signal,AbortSignal.timeout(10000)]),
  });
  if (response.status === 404) return { album:base, delta:null };
  if (!response.ok) throw Error('Album updates unavailable');
  const delta = await response.json();
  const merged:Album|null = mergeCampusUpdates(base,delta,id,site.release);
  const album = merged && {...merged, photos:merged.photos.map(photo => photo.streamed
    ? {...photo, url:site.streamBase + '/' + id + '/' + photo.hash + '.webp'} : photo)};
  return {album,delta};
}
