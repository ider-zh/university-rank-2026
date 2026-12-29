import { existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { previewApi } from './dev-api.mjs';

export function reuseDevAssets(root, logger) {
  const { release } = JSON.parse(readFileSync(new URL('src/data/catalog.json', root), 'utf8'));
  const albums = new URL(`public/media/${release}/campus/`, root);
  if (!existsSync(albums)) {
    logger.warn(`Previewing without local campus albums. Copy existing albums to ${fileURLToPath(albums)} to include them.`);
  }
  // Avoid opening thousands of Windows file watchers while Vite loads the SSR
  // manifest. Anchor to the project so src/data and src/scripts retain HMR.
  const ignored = ['public', 'tests', 'scripts', '.cache']
    .map(dir => fileURLToPath(new URL(dir, root)).replaceAll('\\', '/') + '/**');
  const define = {
    'import.meta.env.PUBLIC_NEWS_API_BASE': JSON.stringify('/'),
    'import.meta.env.PUBLIC_CAMPUS_API_BASE': JSON.stringify('/'),
    'import.meta.env.PUBLIC_PROFILE_API_BASE': JSON.stringify('/'),
  };
  return { vite: { server: { watch: { ignored }, strictPort: true }, define, plugins: [previewApi(root)] } };
}
