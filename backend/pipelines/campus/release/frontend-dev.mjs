import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const frontend = fileURLToPath(new URL('../../../../frontend/', import.meta.url));
const resolve = createRequire(new URL('../../../../frontend/package.json', import.meta.url)).resolve;

export const loadAstro = () => import(pathToFileURL(resolve('astro')));
export const loadBrowser = () => import(pathToFileURL(resolve('puppeteer-core')));
