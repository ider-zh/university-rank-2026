import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';

const modules = JSON.parse(readFileSync('backend/status/modules.json', 'utf8'));

test('snapshot jobs have an installed source directory', () => {
  for (const name of ['news', 'discovery', 'campus', 'campus-db']) {
    assert.equal(modules[name].mode, 'snapshot');
  }
  for (const spec of Object.values(modules)) {
    if (spec.mode === 'snapshot') assert(existsSync(spec.path), 'Missing snapshot path ' + spec.path);
  }
});

test('event modules cannot mask service health or scheduled snapshots', () => {
  for (const id of ['api', 'collector', 'translator', 'catalog', 'model']) {
    assert.notEqual(modules[id]?.mode, 'events', id);
  }
});
