import { verifyMediaLicense } from './media-license.mjs';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { lstatSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { admissions, gaokao, hash, nearby, pick, profiles, supplement, university } from '../../api/site-fields.mjs';
import { validateSchoolProfile } from '../../../contracts/school-profile.mjs';
import { licensed, validManifest } from '../../../contracts/campus.mjs';
import { verifyAssets } from './assets.mjs';
import { scanSchools } from './schools.mjs';

const output = process.argv[2];
const decision = JSON.parse(readFileSync(0, 'utf8'));
const { catalog, sample, frozen } = decision;
const denied = new Set([...decision.withdrawn, ...decision.restricted]);
const isolated = process.env.UNIRANK_ISOLATED_TEST === '1';
const files = new Map();
const used = new Set();
const base = frozen ? '.' : 'public';
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
const data = 'data/' + catalog;
const featured = 'data/' + sample;
const media = 'media/' + catalog;

function raw(root, name, expected) {
  let path = root;
  for (const part of name.split('/')) {
    assert(/^[a-zA-Z0-9_-][a-zA-Z0-9._-]*$/.test(part));
    path = join(path, part);
    assert(!lstatSync(path).isSymbolicLink(), 'Linked source');
  }
  const stat = lstatSync(path);
  assert(stat.isFile() && stat.nlink === 1 && stat.size <= 64 * 1024 ** 2, 'Invalid source');
  const bytes = readFileSync(path);
  const sha = digest(bytes);
  assert(!denied.has(sha), 'Withdrawn or restricted input');
  if (expected !== undefined) assert.equal(sha, expected, 'Source digest mismatch: ' + name);
  return bytes;
}

function bytes(name) {
  assert(files.has(name), 'Unregistered source: ' + name);
  used.add(name);
  return raw(base, name, files.get(name));
}

function read(name, release) {
  const item = JSON.parse(bytes(name));
  if (release) assert.equal(item.release, release, 'Mixed editions');
  return item;
}

function emit(name, item, root = 'public') {
  const path = join(output, root, name);
  mkdirSync(dirname(path), { recursive: true });
  writeFileSync(path, Buffer.isBuffer(item) ? item : JSON.stringify(item), { flag: 'wx' });
}

const config = (name, value) => emit(name + '.json', value, 'src/data');
const meta = name => frozen ? decision.metadata[name] : JSON.parse(raw('.', 'src/data/' + name + '.json'));

function load(key, dir, release) {
  const name = dir + '/manifest.json';
  if (frozen) {
    assert(typeof frozen[key] === 'string' && hash.test(frozen[key]), 'Missing frozen digest');
    files.set(name, frozen[key]);
  }
  const manifest = read(name, release);
  const paths = new Set();
  for (const item of manifest.files) {
    assert(/^\/(?:[\w-]+\/)*[\w-][\w.-]*\.(json|webp)$/.test(item.path));
    assert(item.path.startsWith('/' + dir + '/') ||
      (key === 'sample' && item.path.startsWith('/media/' + sample + '/')));
    const path = item.path.slice(1);
    assert(!paths.has(path) && path !== name && hash.test(item.sha256));
    paths.add(path);
    if (frozen) files.set(path, item.sha256);
    assert.equal(files.get(path), item.sha256);
    assert.equal(bytes(path).length, item.bytes);
    const legacy = key === 'sample' && (path.startsWith('media/' + sample + '/alumni/') ||
      path.startsWith(featured + '/universities/') && path.endsWith('/alumni.json'));
    if (!legacy) used.delete(path);
  }
  return manifest;
}

function image(item, release, folder, id) {
  const path = item.url;
  assert(typeof path === 'string' && path.startsWith('/media/' + release + '/' + folder + '/' + id + '.'));
  assert(/\.[a-f0-9]{16,64}\.webp$/.test(path));
  const content = bytes(path.slice(1));
  if (item.bytes !== undefined) assert.equal(item.bytes, content.length);
  assert.equal(content.toString('ascii', 0, 4), 'RIFF');
  assert.equal(content.toString('ascii', 8, 12), 'WEBP');
  if (item.sha256 !== undefined) assert.equal(digest(content), item.sha256);
  emit(path.slice(1), content);
  return path;
}

if (frozen) {
  for (const [name, sha] of Object.entries(frozen.members ?? {})) {
    assert(name.startsWith(media + '/') || name.startsWith('school-profiles/v1/' + catalog + '/') ||
      /^data\/gaokao-20\d{2}\//.test(name) || name === 'news/bennu.png', 'Invalid frozen section');
    assert(typeof sha === 'string' && hash.test(sha));
    files.set(name, sha);
  }
  assert(Object.keys(frozen).every(key => ['catalog', 'sample', 'overviews', 'us-data', 'members', 'featured'].includes(key)));
} else {
  verifyAssets('.', decision, isolated, files);
  for (const [key, release] of [['catalog', catalog], ['release', sample]]) assert.deepEqual(meta(key), { release });
}
config('catalog', { release: catalog });
config('release', { release: sample });

const manifest = load('catalog', data, catalog);
const ranking = read(data + '/ranking.json', catalog).universities;
const schools = new Map(ranking.map(row => [row.id, university(row)]));
assert(schools.size && schools.size === ranking.length && schools.size === manifest.universityCount);
for (const row of ranking) {
  const path = data + '/universities/' + row.id + '.json';
  const detail = read(path, catalog);
  assert.deepEqual(detail.university, row);
  assert.equal(detail.sourceSnapshot, manifest.sourceSnapshot);
  emit(path, { ...pick(detail, ['schemaVersion']), release: catalog,
    university: schools.get(row.id), profiles: profiles(detail.profiles) });
}
emit(data + '/ranking.json', { release: catalog, universities: [...schools.values()] });
const subjects = manifest.subjects.map(subject => {
  const path = data + '/subjects/' + subject.id + '.json';
  assert(/^[\w-]+$/.test(subject.id) && subject.url === '/' + path);
  const value = read(path, catalog);
  assert.equal(value.source, 'legacy-2025');
  assert.equal(value.rows.length, subject.count);
  const ids = new Set();
  const rows = value.rows.map(row => {
    assert(schools.has(row.id) && !ids.has(row.id) && Number.isSafeInteger(row.rank) && row.rank > 0 && Number.isFinite(row.score));
    ids.add(row.id);
    return pick(row, ['id', 'rank', 'score']);
  });
  emit(path, { release: catalog, source: value.source, rows });
  return pick(subject, ['id', 'name', 'url', 'count']);
});
emit(data + '/manifest.json', { ...pick(manifest, ['release', 'universityCount', 'excludedCount', 'status']), subjects });

if (frozen && Object.hasOwn(frozen, 'featured')) {
  assert(!Object.hasOwn(frozen, 'sample') && hash.test(frozen.featured));
  const manifestPath = featured + '/manifest.json';
  files.set(manifestPath, frozen.featured);
  const sampleIndex = read(manifestPath, sample);
  const corePath = featured + '/ranking/core.json';
  const items = sampleIndex.files.filter(item => item.path === '/' + corePath);
  assert(items.length === 1 && hash.test(items[0].sha256));
  files.set(corePath, items[0].sha256);
  assert.equal(bytes(corePath).length, items[0].bytes);
  const core = read(corePath, sample);
  const ids = core.universities.map(row => row.id);
  assert.deepEqual(ids, sampleIndex.universityIds);
  assert(ids.length && ids.length === new Set(ids).size && ids.every(id => schools.has(id)));
  emit(corePath, { release: sample, universities: ids.map(id => ({ id, logo: null })) });
} else if (frozen && !Object.hasOwn(frozen, 'sample')) {
  emit(featured + '/ranking/core.json', { release: sample, universities: [] });
} else {
  projectSample();
}

function projectSample() {
  const sampleManifest = load('sample', featured, sample);
  const core = read(featured + '/ranking/core.json', sample);
  assert.deepEqual(core.universities.map(u => u.id), sampleManifest.universityIds);
  const featuredSchools = core.universities.map(({ id, logo }) => {
    assert(schools.has(id));
    const dir = featured + '/universities/' + id;
    for (const locale of ['zh', 'en']) {
      const profile = read(dir + '/profile.' + locale + '.json', sample);
      assert(profile.id === id && profile.locale === locale && profile.sourceSnapshot === sampleManifest.sourceSnapshot);
    }
    return { id, logo: logo ? { url: image(logo, sample, 'logos', id) } : null };
  });
  read(featured + '/quality-summary.json', sample);
  emit(featured + '/ranking/core.json', { release: sample, universities: featuredSchools });
  emit(featured + '/manifest.json', { release: sample, universityIds: sampleManifest.universityIds });
}

for (const kind of ['overviews', 'us-data']) {
  if (frozen && !Object.hasOwn(frozen, kind)) continue;
  const dir = kind + '/' + catalog;
  const section = load(kind, dir, catalog);
  assert.equal(section.ids.length, section.files.length);
  for (const id of section.ids) {
    assert(schools.has(id));
    const path = dir + '/' + id + '.json';
    const item = read(path, catalog);
    if (frozen) assert(!item.polish, 'Polish needs independent approval');
    emit(path, supplement(kind === 'overviews' ? 'overview' : 'us', item, id, catalog));
  }
}

const images = Object.fromEntries([...schools.keys()].map(id => [id, { logo: null, hero: null }]));
if (frozen && !frozen.members) {
  config('site', { coverId: null, display: {} });
  config('nearby-credits', []);
  config('gaokao-links', []);
  config('gaokao-campus-codes', []);
  emit('data/admissions-schools.json', {});
} else {
  await extras();
}
emit(media + '/manifest.json', { release: catalog, universities: images });
assert.deepEqual([...files.keys()].filter(path => !used.has(path)), [], 'Unexpected or unreferenced assets');

async function extras() {
  const { coverId, display, news = [] } = decision.site ?? { coverId: null, display: {} };
  assert(display && typeof display === 'object' && !Array.isArray(display));
  const inline = new Set();
  for (const row of decision.activeCredits ?? []) {
    assert(schools.has(row.id) && hash.test(row.hash) && !denied.has(row.hash), 'Invalid live credit');
    inline.add(row.id + '/' + row.hash);
  }
  const placements = frozen && !decision.metadata ? [] : meta('nearby-credits').map(nearby);
  assert(coverId === null || schools.has(coverId));
  for (const [id, overrides] of Object.entries(display)) {
    assert(schools.has(id));
    assert(overrides && typeof overrides === 'object' && !Array.isArray(overrides));
    for (const [key, action] of Object.entries(overrides)) {
      assert(hash.test(key) && ['omit', 'clockwise'].includes(action));
    }
  }
  const credits = news.map(entry => {
    assert(entry.path === '/news/bennu.png' && entry.credit && entry.license === 'Public domain');
    assert(entry.source.startsWith('https://commons.wikimedia.org/wiki/File:'));
    const image = bytes(entry.path.slice(1));
    assert.equal(image.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
    emit(entry.path.slice(1), image);
    return pick(entry, ['path', 'credit', 'license', 'source']);
  });
  const source = !frozen || files.has(media + '/manifest.json') ? read(media + '/manifest.json', catalog).universities : null;
  if (source) assert.deepEqual(Object.keys(source).sort(), [...schools.keys()].sort());
  for (const id of schools.keys()) {
    const detail = media + '/universities/' + id + '.json';
    if (!frozen || files.has(detail)) assert.deepEqual(read(detail, catalog), { id, release: catalog, ...source[id] });
    for (const kind of ['hero', 'logo']) {
      const item = source?.[id][kind];
      if (!item) continue;
      if (frozen && denied.has(item.sha256)) {
        assert(!files.has(item.url.slice(1)), 'Denied media still in inventory');
        continue;
      }
      if (frozen || !isolated) verifyMediaLicense(item);
      assert(hash.test(item.sha256));
      images[id][kind] = {
        ...pick(item, ['sha256', 'width', 'height', 'sourceUrl', 'sourcePage', 'artist', 'license', 'licenseUrl', 'attribution']),
        url: image(item, catalog, kind + 's', id),
      };
    }
    const path = media + '/campus/' + id + '.json';
    if (files.has(path)) {
      const album = read(path, catalog);
      assert(validManifest(album, id, catalog), 'Invalid album');
      const photos = album.photos.filter(item => !frozen || !denied.has(item.hash)).map(item => {
        if (frozen || !isolated) assert(item.rightsStatus === 'licensed' && item.credits.length && item.credits.every(licensed), 'Unlicensed campus photo');
        inline.add(id + '/' + item.hash);
        const content = bytes(item.url.slice(1));
        assert.equal(digest(content), item.hash);
        emit(item.url.slice(1), content);
        return { ...pick(item, ['hash', 'width', 'height', 'low', 'small', 'total', 'rightsStatus', 'url']),
          caption: item.caption, parts: item.parts,
          credits: item.credits.map(credit => pick(credit, ['title', 'author', 'source', 'license', 'licenseUrl'])) };
      });
      if (photos.length) emit(path, { schemaVersion: 1, release: catalog, id, photos });
    }
    const profile = 'school-profiles/v1/' + catalog + '/' + id + '.json';
    if (files.has(profile)) {
      const result = validateSchoolProfile(read(profile, catalog), { release: catalog, qid: id });
      assert(result.ok, 'Invalid school profile');
      emit(profile, result.profile);
    }
  }
  if (frozen) {
    for (const [id, entries] of Object.entries(display)) {
      for (const key of Object.keys(entries)) if (images[id].hero?.sha256 !== key) delete entries[key];
      if (!Object.keys(entries).length) delete display[id];
    }
  }
  config('site', { coverId: frozen && !images[coverId]?.hero ? null : coverId, display, news: credits });
  // Inline credits can apply to a separately delivered campus update.
  config('nearby-credits', placements.filter(row => !denied.has(row.hash) &&
    (row.cover ? images[row.id]?.hero?.sha256 === row.hash : inline.has(row.id + '/' + row.hash))));
  const content = 'content/' + catalog;
  if (files.has(content + '/manifest.json')) {
    const entries = read(content + '/manifest.json', catalog);
    for (const id of entries.ids) {
      assert(schools.has(id));
      const path = content + '/' + id + '.json';
      emit(path, supplement('content', read(path, catalog), id, catalog));
    }
  }
  const gaokaoYears = [...new Set([...files.keys()]
    .map(name => /^data\/gaokao-(20\d{2})\/index\.json$/.exec(name))
    .filter(Boolean).map(m => Number(m[1])))].sort((a, b) => a - b);
  if (frozen && gaokaoYears.length === 0) {
    config('gaokao-links', []);
    config('gaokao-campus-codes', []);
    emit('data/admissions-schools.json', {});
    return;
  }
  const { directory } = scanSchools(path => {
    if (path === 'src/data/catalog.json') return { release: catalog };
    if (path === 'src/data/gaokao-links.json') return meta('gaokao-links');
    return read(path.slice(7));
  }, gaokaoYears.length ? gaokaoYears : [2025, 2026]);
  emit('data/admissions-schools.json', directory);
  for (const key of ['links', 'campus-codes']) {
    config('gaokao-' + key, await admissions(key, () => meta('gaokao-' + key)));
  }
  for (const year of (gaokaoYears.length ? gaokaoYears : [2025, 2026])) {
    const dir = 'data/gaokao-' + year + '/';
    const json = path => read(path.slice(7));
    const index = await gaokao(year, 'index.json', json);
    emit(dir + 'index.json', index);
    emit(dir + 'school-provinces.json', await gaokao(year, 'school-provinces.json', json));
    for (const province of index.provinces) {
      for (const { file } of province.files) emit(dir + file, await gaokao(year, file, json));
    }
  }
}
