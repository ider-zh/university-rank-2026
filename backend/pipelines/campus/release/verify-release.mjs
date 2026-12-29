// Verify the recoverable campus release set against local archives and (for
// Q13371) the retained CDN objects. No remote delete or upload happens here.
//
// Usage: node backend/pipelines/campus/release/verify-release.mjs --out <evidence-dir>
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { join, relative } from 'node:path';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import sharp from 'sharp';

const args = process.argv.slice(2);
const out = args[args.indexOf('--out') + 1] || 'reports/campus-verify';
const root = process.cwd();
const manifest = JSON.parse(await readFile(join(root, 'archives/campus-release/release-manifest.json'), 'utf8'));
await mkdir(out, { recursive: true });

const sha = (b) => createHash('sha256').update(b).digest('hex');

const rows = [];
for (const item of manifest.items) {
  const localPath = join(root, 'archives/campus-release', item.qid, item.sha256 + '.webp');
  const row = {
    qid: item.qid, sha256: item.sha256, localPath: relative(root, localPath),
    localExists: false, localHashMatch: false, decodeOk: false, width: null, height: null,
    cdnUrl: null, cdnStatus: null, cdnContentType: null, cdnBytes: null, cdnHashMatch: null,
    source: 'archives/campus-release', error: null,
  };
  try {
    const bytes = await readFile(localPath);
    row.localExists = true;
    row.localHashMatch = sha(bytes) === item.sha256;
    const meta = await sharp(bytes, { failOn: 'warning' }).metadata();
    row.decodeOk = meta.format === 'webp';
    row.width = meta.width;
    row.height = meta.height;
  } catch (err) {
    row.error = String(err.message || err);
  }
  rows.push(row);
}

// Q13371 retained CDN objects: fetch and verify byte hash + decode.
const cdnRows = rows.filter(r => r.qid === 'Q13371');
for (const row of cdnRows) {
  row.cdnUrl = `https://cdn.knogen.com:10444/buckets/unirank-campus/${row.qid}/${row.sha256}.webp`;
  try {
    const res = await fetch(row.cdnUrl, { redirect: 'follow' });
    row.cdnStatus = res.status;
    row.cdnContentType = res.headers.get('content-type');
    const bytes = Buffer.from(await res.arrayBuffer());
    row.cdnBytes = bytes.length;
    row.cdnHashMatch = sha(bytes) === row.sha256;
  } catch (err) {
    row.error = `CDN: ${err.message || err}`;
  }
}

const summary = {
  release: manifest.releaseBasis ? 'release-manifest v1' : 'release-manifest v1',
  total: rows.length,
  localOk: rows.filter(r => r.localExists && r.localHashMatch && r.decodeOk).length,
  localMissing: rows.filter(r => !r.localExists).map(r => `${r.qid}/${r.sha256.slice(0, 12)}`),
  localHashMismatch: rows.filter(r => r.localExists && !r.localHashMatch).map(r => `${r.qid}/${r.sha256.slice(0, 12)}`),
  cdnChecked: cdnRows.length,
  cdnOk: cdnRows.filter(r => r.cdnStatus === 200 && r.cdnHashMatch && r.decodeOk).length,
  cdnFailed: cdnRows.filter(r => !(r.cdnStatus === 200 && r.cdnHashMatch)).map(r => ({
    qid: r.qid, sha256: r.sha256, status: r.cdnStatus, error: r.error,
  })),
};

await writeFile(join(out, 'release-verify.json'), JSON.stringify({ summary, rows }, null, 2) + '\n');
const csv = ['qid,sha256,localExists,localHashMatch,decodeOk,cdnStatus,cdnBytes,cdnHashMatch,error'];
for (const r of rows) {
  csv.push([r.qid, r.sha256, r.localExists, r.localHashMatch, r.decodeOk, r.cdnStatus ?? '', r.cdnBytes ?? '', r.cdnHashMatch ?? '', `"${(r.error || '').replace(/"/g, '""')}"`].join(','));
}
await writeFile(join(out, 'release-verify.csv'), csv.join('\n') + '\n');
console.log(JSON.stringify(summary, null, 2));
