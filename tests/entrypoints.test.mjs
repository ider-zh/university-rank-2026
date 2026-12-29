import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';

test('root commands resolve to tracked scripts and package targets', () => {
  const files = existsSync('.git')
    ? new Set(execFileSync('git', ['ls-files', '-z'], { encoding: 'utf8', maxBuffer: 8 * 1024 * 1024 }).split('\0'))
    : null;
  const check = path => assert(existsSync(path) && (!files || files.has(path)), path);
  const scripts = file => JSON.parse(readFileSync(file, 'utf8')).scripts;
  const commands = scripts('package.json');
  for (const command of Object.values(commands)) {
    for (const part of command.split(' && ')) {
      const [program, target, arg, sub, name] = part.split(' ');
      if (program === 'npm') {
        if (target === '--prefix') {
          const file = arg + '/package.json';
          check(file);
          assert(scripts(file)[sub === 'run' ? name : sub], part);
        } else assert(target === 'run' && commands[arg], part);
      } else if (program === 'python' && target === '-m') {
        if (arg !== 'pytest') check(arg.replaceAll('.', '/') + '.py');
      } else if (program === 'node' && target === '--test') {
        for (const glob of part.matchAll(/"([^"]+)"/g)) assert(process.getBuiltinModule('fs').globSync(glob[1]).length, part);
      } else {
        assert(['node', 'python'].includes(program), part);
        check(target);
        if (arg?.endsWith('.py')) check(arg);
      }
    }
  }
  for (const [, file] of readFileSync('validate-publication.mjs', 'utf8').matchAll(/'([\w-]+\.(?:py|mjs))'/g)) {
    check('backend/pipelines/publication/' + file);
  }
});

test('publication validation fails on an invalid external release pointer', t => {
  const dir = mkdtempSync(join(tmpdir(), 'invalid-publication-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  mkdirSync(join(dir, 'src/data'), { recursive: true });
  writeFileSync(join(dir, 'src/data/release.json'), '{"release":"../invalid"}');
  const result = spawnSync(process.execPath, ['validate-publication.mjs', dir], { encoding: 'utf8' });
  assert.equal(result.status, 1);
  assert.doesNotMatch(result.stderr, /MODULE_NOT_FOUND|ENOENT/);
  assert.match(result.stderr, /pointer|release|sample|pattern/i);
});
