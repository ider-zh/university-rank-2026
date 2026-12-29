import { loadAstro, frontend } from './frontend-dev.mjs';
import { cp, readFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { previewStatus } from './preview-status.mjs';

const { build, preview } = await loadAstro();
// This directory is outside the site's public/ and dist/ trees.
const outDir = process.argv.includes('--stage') ? 'archives/campus-qa-stage' : 'archives/campus-qa-site';
const { release } = JSON.parse(await readFile(join(frontend, 'src/data/catalog.json')));
if (!process.argv.includes('--serve')) {
  process.env.PUBLIC_CAMPUS_QA = 'loopback';
  await build({ root: frontend, outDir: resolve(outDir), vite: { define: { __CAMPUS_QA__: 'true' } } });
  await cp('archives/campus-preview', join(outDir, 'media', release, 'campus'), { recursive: true });
}
await previewStatus(outDir);
if (!process.argv.includes('--build-only')) await preview({ root: frontend, outDir: resolve(outDir), server: { host: '127.0.0.1', port: 4422 } });
