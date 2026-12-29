/** Import the collector's isolated v1 files. The source and its receipts are read-only. */
import { readFile, readdir, mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { sha } from './album.mjs';
import { validateAlbum } from './interface.mjs';

const source = process.argv[2];
if (!source) throw new Error('Preview source directory required');
const target = 'archives/campus-v1';
await mkdir(target, { recursive: true });
let count = 0;
for (const file of (await readdir(source)).filter(f => /^Q\d+\.json$/.test(f)).sort()) {
  const album = validateAlbum(JSON.parse(await readFile(join(source, file))), file);
  const cache = join('archives/campus', album.qid);
  await mkdir(cache, { recursive: true });
  for (const item of album.items) {
    if (['missing', 'suppressed'].includes(item.status)) continue;
    const name = item.sha256 + '.webp';
    const bytes = await readFile(join(source, album.qid === 'Q13371' ? '../../harvard' : '../derivatives', name));
    if (sha(bytes) !== item.sha256) throw new Error('E_HASH ' + item.key);
    await writeFile(join(cache, name), bytes);
    count++;
  }
  await writeFile(join(target, file), JSON.stringify(album, null, 2) + '\n');
}
console.log('Local preview WebP objects:', count);
