// Read-only check of an already reviewed static projection. Never copies data.
import { createHash } from 'node:crypto';
import { lstat, readFile, readdir } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';
import { approvedRows, limit, parseProjection, personBio, validCover, validEnvelope, validIndex } from '../src/lib/school-extras.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const catalogFile = async name => JSON.parse(await readFile(join(root, name), 'utf8'));
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const check = (ok, message) => { if (!ok) throw Error(message); };

async function file(path, max) {
  const stat = await lstat(path);
  check(stat.isFile() && stat.size <= max, 'Expected a bounded regular file');
  return readFile(path);
}

async function json(path) {
  const bytes = await file(path, limit);
  const data = parseProjection(bytes);
  return { data, hash: sha(bytes) };
}

async function verifySchool(data, id, schools, release) {
  check(schools.has(id) && validEnvelope(data, id), 'Unknown school or invalid publication');
  const { people, courses } = approvedRows(data, id);
  check(people.length + courses.length > 0, 'Omit empty schools');
  check(people.length === data.people.length && courses.length === data.courses.length,
    'Rejected or duplicate record in ' + id);
  for (const row of courses) {
    check(!Object.hasOwn(row, 'cover') || validCover(row.cover), 'Invalid cover approval in ' + id);
  }
  if (!people.length) return;
  const roster = await catalogFile('public/data/' + release + '/universities/' + id + '/alumni.json');
  check(roster.universityId === id && roster.release === release, 'Roster mismatch');
  for (const row of people) {
    const member = roster.people.find(p => p.id === row.person_qid);
    check(member && Object.keys(row.locales).every(lang => personBio([row], member, lang)),
      'Unknown person or name mismatch in ' + id);
  }
}

export async function validateExtras(path, entryOnly = false) {
  const { release: catalog } = await catalogFile('src/data/catalog.json');
  const { release } = await catalogFile('src/data/release.json');
  const schools = new Set((await catalogFile('public/data/' + catalog + '/ranking.json')).universities.map(s => s.id));
  if (entryOnly) {
    const { data, hash } = await json(path);
    await verifySchool(data, data.qid, schools, release);
    return { qid: data.qid, sha256: hash, file: data.qid + '-' + hash + '.json' };
  }
  const expected = new Set(['index.json']);
  const urls = new Set();
  const { data: index } = await json(join(path, 'index.json'));
  check(validIndex(index), 'Invalid school extras index');
  let bios = 0;
  for (const [id, hash] of Object.entries(index.by_qid)) {
    const name = id + '-' + hash + '.json';
    const packet = await json(join(path, name));
    check(hash === packet.hash, 'Digest mismatch in ' + id);
    await verifySchool(packet.data, id, schools, release);
    expected.add(name);
    bios += packet.data.people.length;
    for (const row of packet.data.courses) {
      check(!urls.has(row.url), 'Overlapping course ownership in ' + id);
      urls.add(row.url);
      if (!row.cover) continue;
      const dir = 'covers/' + id;
      const image = dir + '/' + row.cover.sha256 + '.webp';
      check((await lstat(join(path, 'covers'))).isDirectory() && (await lstat(join(path, dir))).isDirectory(), 'Invalid cover folder');
      const bytes = await file(join(path, image), 512 * 1024);
      check(sha(bytes) === row.cover.sha256, 'Cover digest mismatch in ' + id);
      const photo = sharp(bytes, { limitInputPixels: 4000000, failOn: 'warning' });
      const meta = await photo.metadata();
      check(meta.format === 'webp' && !meta.exif && !meta.xmp && !meta.iptc && !meta.comments?.length
        && (meta.pages ?? 1) === 1, 'Expected a static WebP without identifying metadata');
      await photo.raw().toBuffer();
      expected.add('covers');
      expected.add(dir);
      expected.add(image);
    }
  }
  for (const name of await readdir(path, { recursive: true })) {
    check(expected.has(name.replaceAll('\\', '/')), 'Unexpected content in public school extras tree');
  }
  return { schools: Object.keys(index.by_qid).length, courses: urls.size, bios };
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const entry = process.argv[2] === '--entry';
  const path = entry ? process.argv[3] : process.argv[2] ?? join(root, 'public/data/school-extras/v1');
  try {
    console.log('School extras:', await validateExtras(path, entry));
  } catch (error) {
    console.error(error instanceof SyntaxError ? 'Invalid school extras JSON' : error.message);
    process.exitCode = 1;
  }
}
