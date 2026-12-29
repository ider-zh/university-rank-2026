import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../../../', import.meta.url));
export const dataPath = (...parts) => resolve(process.env.UNIRANK_DATA_ROOT || root, ...parts);
