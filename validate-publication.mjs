import { spawnSync } from 'node:child_process';
import { resolve } from 'node:path';

const root = resolve(process.argv[2] || process.env.UNIRANK_DATA_ROOT || '.');
for (const file of [
  'validate-data.mjs', 'validate-catalog.mjs', 'media-validate.mjs', 'content_validate.py',
  'validate-simplified.mjs', 'validate-supplements.mjs', 'overview_validate.py',
]) {
  const command = file.endsWith('.py') ? 'python' : process.execPath;
  const result = spawnSync(command, ['backend/pipelines/publication/' + file, root], {
    stdio: 'inherit', env: { ...process.env, UNIRANK_DATA_ROOT: root, PYTHONUTF8: '1' },
  });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}
