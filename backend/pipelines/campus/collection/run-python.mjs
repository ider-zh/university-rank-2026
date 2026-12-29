// Cross-platform Python launcher for campus scripts.
//
// Usage: node backend/pipelines/campus/collection/run-python.mjs <script.py> [args...]
//
// Some Windows hosts only expose `python` on PATH (the `python3` alias is the
// Microsoft Store stub and exits 9009). This launcher probes a small candidate
// list (`python3` -> `python` -> `py`) with `--version`, then runs the target
// script with the first working interpreter, forwarding stdout/stderr and the
// exit code. It does not hard-code a Windows-only shell.

import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

const scriptPath = process.argv[2];
const pyArgs = process.argv.slice(3);

if (!scriptPath) {
  console.error('run-python: missing <script.py> argument');
  process.exit(1);
}

const root = resolve(fileURLToPath(new URL('../../../../', import.meta.url)));
const target = resolve(root, scriptPath);

// Order: POSIX hosts normally provide `python3`; Windows hosts may only have
// `python` or the `py` launcher.
const candidates = process.platform === 'win32'
  ? ['python', 'py', 'python3']
  : ['python3', 'python', 'py'];

function probe(exe) {
  return new Promise((resolveProbe) => {
    let child;
    try {
      child = spawn(exe, ['--version'], { stdio: 'ignore', shell: false });
    } catch {
      resolveProbe(null);
      return;
    }
    child.on('error', () => resolveProbe(null));
    child.on('exit', (code) => resolveProbe(code === 0 ? exe : null));
  });
}

async function main() {
  let interpreter = null;
  for (const candidate of candidates) {
    interpreter = await probe(candidate);
    if (interpreter) break;
  }

  if (!interpreter) {
    console.error(`run-python: no working Python interpreter found (tried ${candidates.join(', ')})`);
    process.exit(127);
  }

  const child = spawn(interpreter, [target, ...pyArgs], {
    stdio: 'inherit',
    shell: false,
    cwd: root,
  });

  child.on('error', (err) => {
    console.error(`run-python: failed to launch ${interpreter}: ${err.message}`);
    process.exit(1);
  });
  child.on('exit', (code, signal) => {
    if (signal) process.exitCode = 1;
    else process.exitCode = code ?? 1;
  });
}

main();
