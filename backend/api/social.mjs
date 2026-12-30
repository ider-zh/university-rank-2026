import { lstat } from 'node:fs/promises';
import { join } from 'node:path';
import { digest, read } from './site-snapshot.mjs';

const schoolPath = /^\/api\/v1\/universities\/(Q[1-9]\d{0,14})\/(social|videos|video-series\/([\w:-]{1,128}))$/;
const statusPath = '/api/v1/status/social-media';

async function checked(root, folder, hash) {
  if (typeof hash !== 'string' || !/^[a-f0-9]{64}$/.test(hash)) throw Error();
  const raw = await read(root, folder + '/' + hash, 64 * 1024 ** 2);
  if (digest(raw) !== hash) throw Error();
  return JSON.parse(raw);
}

function single({ platform, id, title, url, thumbnail_url, published_at, duration_seconds,
                  embeddable, account_id, part, cid, source_kind, published_date }) {
  return { kind: 'single', platform, id, title, url, thumbnail_url, published_at,
    duration_seconds, embeddable, episode_count: 1, account_id, part, cid, source_kind, published_date };
}

function newest(a, b) {
  if (a.published_date || b.published_date) {
    if (!a.published_date) return -1;
    if (!b.published_date) return 1;
    return b.published_date.localeCompare(a.published_date) || a.id.localeCompare(b.id);
  }
  return Date.parse(b.published_at) - Date.parse(a.published_at) || a.id.localeCompare(b.id);
}

function selection({ id, platform, title, account_id, source_kind, url, published_date, episodes }) {
  return { kind: 'series', id, platform, title, account_id, source_kind, url, published_date,
    published_at: null, duration_seconds: null, thumbnail_url: null, embeddable: false,
    selected_count: episodes.length, episode_count: null };
}

function project(school, updated_at, route, requested, now) {
  const { qid } = school;
  const accounts = school.accounts.filter(a => Date.parse(a.expires_at) > now);
  let expires_at;
  function deadline(row) {
    if (!expires_at || Date.parse(row.expires_at) < Date.parse(expires_at)) expires_at = row.expires_at;
  }
  accounts.forEach(deadline);
  if (route === 'social') {
    return { qid, updated_at, expires_at, accounts: accounts.map(({ platform, account_id, name, url }) =>
      ({ platform, account_id, name, url })) };
  }
  const visible = row => Date.parse(row.expires_at) > now &&
    accounts.some(a => a.platform === row.platform && a.account_id === row.account_id);
  const groups = new Map(school.series.filter(visible).map(s => [s.id, { ...s, episodes: [] }]));
  const items = [];
  for (const video of school.videos.filter(visible)) {
    deadline(video);
    const group = groups.get(video.series_id);
    if (group && group.platform === video.platform && group.account_id === video.account_id) {
      group.episodes.push(video);
    } else if (!video.series_id) {
      items.push(single(video));
    }
  }
  if (requested) {
    const group = groups.get(requested);
    if (!group?.episodes.length) return null;
    const { id, title, platform, episodes } = group;
    episodes.sort((a, b) => a.position - b.position || newest(a, b));
    if (group.source_kind === 'university_article') {
      return { qid, expires_at, ...selection(group), episodes: episodes.map(single) };
    }
    return { qid, id, title, platform, expires_at, episodes: episodes.map(single) };
  }
  for (const group of groups.values()) {
    const { id, title, episodes } = group;
    if (!episodes.length) continue;
    if (group.source_kind === 'university_article') {
      items.push(selection(group));
      continue;
    }
    const latest = episodes.sort(newest)[0];
    const { platform, url, thumbnail_url, published_at, duration_seconds, embeddable, account_id } = latest;
    items.push({ kind: 'series', platform, id, title, url, thumbnail_url, published_at,
      duration_seconds, embeddable, episode_count: episodes.length, account_id });
  }
  return { qid, updated_at, expires_at, items: items.sort(newest) };
}

export function socialHandler(root, isolated = process.env.UNIRANK_ISOLATED_TEST === '1') {
  let cached;
  async function current() {
    const { version } = JSON.parse(await read(root, 'current.json', 256));
    if (typeof version !== 'string' || !/^[a-f0-9]{64}$/.test(version)) throw Error();
    return version;
  }
  return async (req, res, send) => {
    res.setHeader('Cache-Control', 'private, no-store');
    res.setHeader('X-Robots-Tag', 'noindex, nofollow');
    if (!['GET', 'HEAD'].includes(req.method)) {
      res.setHeader('Allow', 'GET, HEAD');
      return send(405, { error: 'method_not_allowed' });
    }
    if (req.url.includes('?')) return send(400, { error: 'invalid_request' });
    const match = schoolPath.exec(req.url);
    const missing = () => send(404, { error: 'not_found' });
    if (!match && req.url !== statusPath) return missing();
    try {
      const version = await current();
      const stat = await lstat(join(root, 'indexes', version), { bigint: true });
      const stamp = [version, stat.ino, stat.size, stat.ctimeNs, stat.mtimeNs].join(':');
      if (cached?.stamp !== stamp) {
        const index = await checked(root, 'indexes', version);
        if (index.schema !== 'social-v1' || index.scope !== (isolated ? 'isolated' : 'public')) throw Error();
        cached = { stamp, index };
      }
      const { status, schools } = cached.index;
      if (!match) {
        if (await current() !== version) throw Error();
        return send(200, status);
      }
      const [, qid, route, requested] = match;
      const hash = schools[qid];
      const school = hash ? await checked(root, 'objects', hash) : { qid, accounts: [], videos: [], series: [] };
      if (school.qid !== qid || await current() !== version) throw Error();
      const body = project(school, status.updated_at, route, requested, Date.now());
      return body ? send(200, body) : missing();
    } catch {
      return send(503, { error: 'unavailable' });
    }
  };
}
