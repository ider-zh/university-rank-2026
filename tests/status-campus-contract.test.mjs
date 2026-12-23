import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import Ajv from 'ajv';

const json = (path) => JSON.parse(readFileSync(path, 'utf8'));
const modules = json('backend/status/modules.json');
const check = new Ajv().compile(json('schemas/status-v1.json'));

test('v1 typed event, rejects extra fields and mixed kinds', () => {
  const base = { v: 1, module: 'wiki', id: 'a'.repeat(64), at: 100 };
  for (const e of [
    { kind: 'heartbeat', active: 1, backlog: 2 },
    { kind: 'task', ok: false },
    { kind: 'usage', tokens: 75 },
    { kind: 'output', action: 'added' },
    { kind: 'output', action: 'updated', count: 17496 },
  ]) {
    assert(check({ ...base, ...e }));
    assert(!check({ ...base, ...e, detail: 'x' }));
    assert(!check({ ...base, ...e, v: 2 }));
  }
  assert(!check({ ...base, kind: 'heartbeat', tokens: 1 }));
  assert(!check({ ...base, kind: 'output', action: 'added', count: 0 }));
});

test('campus, news and discovery are registered snapshot modules', () => {
  for (const name of ['news', 'discovery', 'campus']) {
    assert.equal(modules[name].mode, 'snapshot');
    assert.ok(existsSync(modules[name].path), 'Missing registered path ' + modules[name].path);
  }
  assert.equal(modules.campus.path, 'scripts/campus');
});

test('backend and scripts subdirectories are covered by the registry', () => {
  const all = Object.values(modules).flatMap((m) => [m.path, ...(m.aliases ?? [])]);
  const paths = new Set(all);
  assert.equal(all.length, paths.size, 'Duplicate module path');
  for (const parent of ['backend', 'scripts']) {
    if (!existsSync(parent)) continue;
    for (const entry of readdirSync(parent, { withFileTypes: true })) {
      if (!entry.isDirectory() || ['__pycache__', 'status', 'node_modules'].includes(entry.name)) continue;
      const path = parent + '/' + entry.name;
      assert(paths.has(path), 'Register ' + path + ' in backend/status/modules.json');
    }
  }
});

test('module names, modes and registrations are valid', () => {
  for (const [name, { mode }] of Object.entries(modules)) {
    assert.match(name, /^[a-z][a-z0-9-]{0,31}$/);
    assert(['snapshot', 'events'].includes(mode));
  }
  // Snapshot modules are sampled from local state; their directories must exist.
  // Events modules may live in another checkout and are wired there.
  for (const [, spec] of Object.entries(modules)) {
    if (spec.mode === 'snapshot') assert(existsSync(spec.path), 'Missing snapshot path ' + spec.path);
  }
});

test('event modules cannot mask service health or scheduled snapshots', () => {
  for (const id of ['api', 'collector', 'translator', 'catalog', 'model']) {
    assert.notEqual(modules[id]?.mode, 'events', id);
  }
});
