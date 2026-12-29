import { spawn } from 'node:child_process';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const cwd = fileURLToPath(new URL('../../', import.meta.url));

export function runModel(request, { python, root, action = 'run', loopback, live = false }) {
  const args = ['-B', '-m', 'backend.harness', '--root', resolve(root), '--action', action];
  if (loopback) args.push('--loopback', loopback);
  if (live) args.push('--live');
  const payload = JSON.stringify(request);
  return new Promise((accept, reject) => {
    const child = spawn(python, args, {
      cwd, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
      env: { ...process.env, PYTHONUTF8: '1' },
    });
    let output = '';
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', chunk => { output += chunk; });
    child.on('error', reject);
    child.stdin.on('error', reject);
    child.on('close', code => {
      if (code !== 0) return reject(new Error('Harness request rejected'));
      try {
        accept(JSON.parse(output));
      } catch {
        reject(new Error('Invalid harness receipt'));
      }
    });
    child.stdin.end(payload);
  });
}
