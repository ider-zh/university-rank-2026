// Verify packaged Q49088 release manifest against the DB contract.
// WebP hash/decode is covered by verify-release.mjs.
import { readFile, readdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { validManifest } from '../../../../contracts/campus.mjs';

const root = join(dirname(fileURLToPath(import.meta.url)), '..', '..');
const catalog = JSON.parse(await readFile(join(root, 'src/data/catalog.json'), 'utf8'));
const release = catalog.release;
const dir = join(root, 'archives/campus-release/Q49088');
const manifest = JSON.parse(await readFile(join(root, 'archives/campus-release/Q49088.json'), 'utf8'));

const report = { release, validManifest: validManifest(manifest, 'Q49088', release), photos: [] };
const files = await readdir(dir);
for (const photo of manifest.photos) {
  const bytes = await readFile(join(dir, photo.hash + '.webp'));
  const sha = createHash('sha256').update(bytes).digest('hex');
  const credit = photo.credits[0];
  report.photos.push({
    hash: photo.hash, shaMatch: sha === photo.hash, bytes: bytes.length,
    width: photo.width, height: photo.height, author: credit.author, source: credit.source,
    rightsStatus: photo.rightsStatus, hasReviewer: 'reviewer' in photo || 'reviewedAt' in photo,
    filePresent: files.includes(photo.hash + '.webp'),
  });
}
report.allOk = report.validManifest && report.photos.every(p => p.shaMatch && p.filePresent && p.author && p.source && !p.hasReviewer);
console.log(JSON.stringify(report, null, 2));
if (!report.allOk) process.exit(1);
