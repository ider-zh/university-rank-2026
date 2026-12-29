// Live acceptance probe: fetch school pages, campus manifests and every album
// image for the sampled QIDs, record HTTP status / content-type / bytes and
// decode WebP bytes. Writes per-QID HTML, manifest snapshot and a status table.
import { writeFile, mkdir } from 'node:fs/promises';
import { join } from 'node:path';
import sharp from 'sharp';

const BASE = process.argv[2] || 'https://www.unirank.net';
const RELEASE = 'catalog-20260913T072051Z';
const OUT = process.argv[3] || '.';
const QIDS = (process.argv[4] || 'Q13371,Q34433,Q41506,Q16952,Q16955').split(',');
await mkdir(OUT, { recursive: true });

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function fetchRecord(url) {
  const rec = { url, status: null, contentType: null, bytes: null, error: null, redirects: [] };
  try {
    const res = await fetch(url, { redirect: 'follow' });
    rec.status = res.status;
    rec.contentType = res.headers.get('content-type');
    rec.redirects.push(res.url);
    const buf = Buffer.from(await res.arrayBuffer());
    rec.bytes = buf.length;
    rec._buf = buf;
  } catch (err) {
    rec.error = String(err.message || err);
  }
  return rec;
}

const report = { base: BASE, release: RELEASE, probedAt: new Date().toISOString(), schools: [] };

for (const qid of QIDS) {
  const school = { qid, page: null, manifest: null, photos: [], failures: [] };
  const pageUrl = `${BASE}/zh/university/${qid}/`;
  const page = await fetchRecord(pageUrl);
  school.page = { status: page.status, contentType: page.contentType, bytes: page.bytes, error: page.error, finalUrl: page.redirects.at(-1) };
  if (page._buf) await writeFile(join(OUT, `${qid}-zh.html`), page._buf);
  await sleep(300);

  const manifestUrl = `${BASE}/media/${RELEASE}/campus/${qid}.json`;
  const manifest = await fetchRecord(manifestUrl);
  school.manifest = { status: manifest.status, contentType: manifest.contentType, bytes: manifest.bytes, error: manifest.error };
  let manifestJson = null;
  if (manifest._buf && manifest.status === 200) {
    try {
      manifestJson = JSON.parse(manifest._buf.toString('utf8'));
      await writeFile(join(OUT, `${qid}.manifest.json`), JSON.stringify(manifestJson, null, 2) + '\n');
    } catch (err) {
      school.manifest.error = 'JSON parse: ' + err.message;
    }
  }

  if (manifestJson?.photos) {
    for (const photo of manifestJson.photos) {
      const imgUrl = `${BASE}${photo.url}`;
      const img = await fetchRecord(imgUrl);
      let decodeOk = false, width = null, height = null;
      if (img._buf && img.status === 200) {
        try {
          const meta = await sharp(img._buf, { failOn: 'warning' }).metadata();
          decodeOk = meta.format === 'webp';
          width = meta.width; height = meta.height;
        } catch (err) { img.error = 'decode: ' + err.message; }
      }
      const row = { hash: photo.hash, url: photo.url, status: img.status, contentType: img.contentType, bytes: img.bytes, decodeOk, width, height, error: img.error };
      school.photos.push(row);
      if (!(img.status >= 200 && img.status < 300 && decodeOk)) school.failures.push(row);
      await sleep(120);
    }
  }
  report.schools.push(school);
  console.log(`${qid}: page=${school.page.status} manifest=${school.manifest.status} photos=${school.photos.length} failures=${school.failures.length}`);
}

const clean = JSON.parse(JSON.stringify(report, (k, v) => k === '_buf' ? undefined : v));
await writeFile(join(OUT, 'live-probe-report.json'), JSON.stringify(clean, null, 2) + '\n');
const csv = ['qid,hash,url,status,contentType,bytes,decodeOk,width,height,error'];
for (const s of report.schools) for (const p of s.photos) csv.push([s.qid, p.hash, p.url, p.status, p.contentType ?? '', p.bytes ?? '', p.decodeOk, p.width ?? '', p.height ?? '', `"${(p.error || '').replace(/"/g, '""')}"`].join(','));
await writeFile(join(OUT, 'live-image-status.csv'), csv.join('\n') + '\n');
console.log('done');
