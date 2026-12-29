/** Local rehearsal on its own loopback port. Leaves both releases intact. */
import { loadAstro, frontend } from './frontend-dev.mjs';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { createHash } from 'node:crypto';

const { preview } = await loadAstro();
const previous = 'test-results/baseline/dist';
const candidate = 'archives/campus-qa-site';
const host = '127.0.0.1';
const port = 4423;
let active;
async function switchTo(outDir) {
  const start = performance.now();
  await active?.stop();
  active = await preview({ root: frontend, outDir: resolve(outDir), server: { host, port }, logLevel: 'error' });
  assert.equal(active.port, port);
  const switched = performance.now();
  for (const relative of ['index.html', 'zh/university/Q13371/index.html', 'zh/university/index.html',
    'en/university/Q13371/index.html', 'system/status.html']) {
    const res = await fetch(`http://${host}:${port}/${relative.replace('index.html', '')}`);
    assert.equal(res.status, 200);
    const bytes = Buffer.from(await res.arrayBuffer());
    assert.deepEqual(bytes, await readFile(join(outDir, relative)));
    if (relative === 'zh/university/Q13371/index.html') {
      assert.equal(bytes.includes('SchoolGallery.'), outDir === candidate);
      assert(bytes.includes('SchoolNews.'));
      console.log(outDir, createHash('sha256').update(bytes).digest('hex'));
    }
  }
  const res = await fetch(`http://${host}:${port}/media/catalog-20260913T072051Z/campus/Q13371.json`);
  assert.equal(res.status, outDir === candidate ? 200 : 404);
  console.log('switch ms', Math.round(switched - start), 'including verification ms', Math.round(performance.now() - start));
}
try {
  await switchTo(candidate);
  await switchTo(previous);
  await switchTo(candidate);
} finally {
  await active?.stop();
}
