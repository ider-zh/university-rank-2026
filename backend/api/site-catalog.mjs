import assert from 'node:assert/strict';
import { validManifest } from '../../contracts/campus.mjs';
import { validateSchoolProfile } from '../../contracts/school-profile.mjs';
import { admissions, alumni, gaokao, hash, nearby, pick, profiles, qid, supplement, university } from './site-fields.mjs';

const section = /^universities\/(Q[1-9]\d{0,14})(?:\/(media|campus|profile|overview|content|us|alumni))?$/;
const subject = /^subjects\/([\w-]+)$/;
const streamBase = 'https://cdn.knogen.com:10444/buckets/unirank-campus';

export async function createCatalog({ version, release, sample, members, bytes, json, isolated }) {
  const base = '/api/v1/site/' + version;
  const data = 'public/data/' + release;
  const featuredDir = 'public/data/' + sample;
  const media = 'public/media/' + release;
  const [manifest, ranking, core, images, config, credits] = await Promise.all([
    json(data + '/manifest.json'), json(data + '/ranking.json'), json(featuredDir + '/ranking/core.json'),
    json(media + '/manifest.json'), json('src/data/site.json'), json('src/data/nearby-credits.json'),
  ]);
  assert([manifest, ranking, images].every(item => item.release === release) && core.release === sample);
  const universities = ranking.universities.map(university);
  const schools = new Map(universities.map(row => [row.id, row]));
  assert(schools.size && schools.size === universities.length && schools.size === manifest.universityCount);
  const detailFile = id => data + '/universities/' + id + '.json';
  const campusFile = id => media + '/campus/' + id + '.json';
  const alumniFile = id => featuredDir + '/universities/' + id + '/alumni.json';
  const subjects = manifest.subjects.map(item => {
    assert(typeof item.id === 'string' && /^[\w-]+$/.test(item.id));
    const path = 'subjects/' + item.id;
    assert(members.has(data + '/' + path + '.json'));
    return { ...pick(item, ['id', 'name', 'count']), url: base + '/' + path };
  });
  assert.equal(new Set(subjects.map(s => s.id)).size, subjects.length);
  const years = [...members.keys()].flatMap(name => {
    const match = /^public\/data\/gaokao-(20\d\d)\/index\.json$/.exec(name);
    return match ? [Number(match[1])] : [];
  }).sort((a, b) => b - a);
  const { display, coverId } = config;
  assert(display && typeof display === 'object' && !Array.isArray(display));
  for (const [id, entries] of Object.entries(display)) {
    assert(qid.test(id) && entries && typeof entries === 'object' && !Array.isArray(entries));
    for (const [digest, mode] of Object.entries(entries)) assert(hash.test(digest) && ['omit', 'clockwise'].includes(mode));
  }
  assert(coverId === null || (typeof coverId === 'string' && schools.has(coverId)));
  const site = {
    version, release, sample, ...pick(manifest, ['universityCount', 'excludedCount']), subjects, years, coverId,
    alumniIds: [...schools.keys()].filter(id => members.has(alumniFile(id))), nearby: credits.map(nearby), display, streamBase,
  };

  const allowed = new Set();
  function image(asset, edition, folder, id) {
    const path = asset.url;
    const member = members.get('public' + path);
    assert(member && path.startsWith('/media/' + edition + '/' + folder + '/' + id + '.') && path.endsWith('.webp'));
    if (asset.sha256 !== undefined) assert.equal(member.sha256, asset.sha256);
    if (folder !== 'alumni') allowed.add(path);
    return base + path;
  }
  const news = (config.news ?? []).map(entry => {
    assert(/^\/news\/[a-z0-9_-]+\.png$/.test(entry.path) && members.has('public' + entry.path));
    assert(entry.license === 'Public domain' && entry.credit && entry.source.startsWith('https://commons.wikimedia.org/wiki/File:'));
    allowed.add(entry.path);
    return pick(entry, ['credit', 'license', 'source']);
  });
  const logos = {};
  const assets = {};
  for (const id of schools.keys()) {
    assert(members.has(detailFile(id)));
    const entry = images.universities[id];
    const project = kind => {
      const asset = entry[kind];
      if (!asset) return null;
      return {
        ...pick(asset, ['sha256', 'width', 'height', 'sourceUrl', 'sourcePage', 'artist', 'license', 'licenseUrl', 'attribution']),
        url: image(asset, release, kind + 's', id),
      };
    };
    assets[id] = { logo: project('logo'), hero: project('hero') };
    if (assets[id].logo) logos[id] = assets[id].logo.url;
  }
  const featured = core.universities.map(({ id, logo }) => {
    assert(schools.has(id));
    return { id, logo: logo ? { url: image(logo, sample, 'logos', id) } : null };
  });

  async function detail(id) {
    const value = await json(detailFile(id));
    assert.equal(value.release, release);
    assert.deepEqual(university(value.university), schools.get(id));
    return { ...pick(value, ['schemaVersion']), release, university: schools.get(id), profiles: profiles(value.profiles) };
  }
  async function album(id) {
    if (!members.has(campusFile(id))) return;
    const value = await json(campusFile(id));
    assert(validManifest(value, id, release));
    if (!value.photos.length) return;
    const photos = value.photos.map(photo => {
      assert.equal(members.get('public' + photo.url)?.sha256, photo.hash);
      if (!isolated) assert(photo.rightsStatus === 'licensed' && photo.credits.length);
      return {
        ...pick(photo, ['hash', 'width', 'height', 'low', 'small', 'total', 'rightsStatus']),
        url: base + photo.url, caption: photo.caption, parts: photo.parts,
        credits: photo.credits.map(credit => pick(credit, ['title', 'author', 'source', 'license', 'licenseUrl'])),
      };
    });
    return { schemaVersion: 1, release, id, photos };
  }
  async function school(id, kind) {
    if (!schools.has(id)) return;
    if (!kind) return detail(id);
    if (kind === 'media') return { release, id, ...assets[id] };
    if (kind === 'campus') return album(id);
    const file = {
      profile: 'public/school-profiles/v1/' + release + '/' + id + '.json',
      alumni: alumniFile(id),
      overview: 'public/overviews/' + release + '/' + id + '.json',
      content: 'public/content/' + release + '/' + id + '.json',
      us: 'public/us-data/' + release + '/' + id + '.json',
    }[kind];
    if (!members.has(file)) return;
    const value = await json(file);
    if (kind === 'profile') {
      const result = validateSchoolProfile(value, { release, qid: id });
      assert(result.ok);
      return result.profile;
    }
    if (kind === 'alumni') return alumni(value, id, sample, image);
    return supplement(kind, value, id, release);
  }

  async function binary(path) {
    if (!members.has('public' + path)) return;
    if (!allowed.has(path)) {
      const campus = /^\/media\/[^/]+\/campus\/(Q\d+)\/[a-f0-9]{64}\.webp$/.exec(path);
      const sprite = /^\/media\/[^/]+\/alumni\/(Q\d+)\.[\w.-]+$/.exec(path);
      if (campus) {
        const value = await school(campus[1], 'campus');
        if (!value?.photos.some(photo => photo.url === base + path)) return;
      } else if (sprite) {
        const value = await school(sprite[1], 'alumni');
        if (value?.sprite?.url !== base + path) return;
      } else return;
    }
    const body = await bytes('public' + path);
    if (path.endsWith('.png')) assert(body.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex')));
    else assert(body.toString('latin1', 0, 4) === 'RIFF' && body.toString('latin1', 8, 12) === 'WEBP');
    return body;
  }

  let creditCache;
  async function imageCredits() {
    const names = {}, articles = {};
    const ids = [...schools.keys()];
    for (let i = 0; i < ids.length; i += 16) {
      const rows = await Promise.all(ids.slice(i, i + 16).map(detail));
      for (const row of rows) {
        const id = row.university.id;
        names[id] = row.university.names;
        articles[id] = { en: row.profiles.en.wikiUrl, zh: row.profiles.zh.wikiUrl };
      }
    }
    return { names, articles, media: { release, universities: assets }, news,
      campusIds: ids.filter(id => members.has(campusFile(id))) };
  }
  async function get(route) {
    if (route === 'rankings') return { release, universities, logos, featured };
    if (route === 'credits') return creditCache ??= imageCredits().catch(error => { creditCache = undefined; throw error; });
    const board = subject.exec(route);
    if (board) {
      const item = subjects.find(s => s.id === board[1]);
      if (!item) return;
      const value = await json(data + '/' + route + '.json');
      assert(value.release === release && value.rows.length === item.count);
      const ids = new Set();
      const rows = value.rows.map(row => {
        assert(schools.has(row.id) && !ids.has(row.id) && Number.isInteger(row.rank) && row.rank > 0 && Number.isFinite(row.score));
        ids.add(row.id);
        return pick(row, ['id', 'rank', 'score']);
      });
      assert.equal(value.source, 'legacy-2025');
      return { release, source: value.source, rows };
    }
    const match = section.exec(route);
    if (match) return school(match[1], match[2]);
    const directory = /^admissions\/(schools|links|campus-codes)$/.exec(route);
    if (directory) return admissions(directory[1], json);
    const line = /^gaokao\/(20\d\d)\/((?:index|school-provinces|\d+(?:-[a-f0-9]+)?)\.json)$/.exec(route);
    if (line && years.includes(Number(line[1]))) return gaokao(Number(line[1]), line[2], json);
    if (/^(?:media|news)\//.test(route)) return binary('/' + route);
  }
  return { site, get };
}
