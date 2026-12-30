import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import Ajv from 'ajv';
const json = path => JSON.parse(readFileSync(path));
const modules = json('backend/status/modules.json');
const check = new Ajv().compile(json('contracts/status-v1.json'));

test('alumni checkpoints and charges stay in the alumni module', () => {
  const base = {v:1,at:100,module:'alumni',id:'a'.repeat(64)};
  const progress = {run:'b'.repeat(64),start:99,seq:1,target:6,source:'publish',
    stage:'publish',state:'running',counts:{},school:'c'.repeat(64),result:'published',people:16};
  for (const e of [{kind:'progress',progress},{kind:'usage',tokens:20,quota:3}]) {
    assert(check({...base,...e}));
    assert(!check({...base,...e,module:'wiki'}));
  }
  for (const invalid of [{people:17},{school:'Q1'},{result:'pending'},{counts:{name:1}},{seq:0}])
    assert(!check({...base,kind:'progress',progress:{...progress,...invalid}}));
  assert.equal(modules.alumni.mode, 'events');
  assert(modules.alumni.aliases.includes('backend/agents/alumni'));
});

test('v1 typed event, rejects extra fields and mixed kinds', () => {
  const base = {v:1,at:100,module:'wiki',id:'a'.repeat(64)};
  for (const e of [{kind:'heartbeat',active:1,backlog:2},{kind:'task',ok:false},
    {kind:'usage',tokens:75},{kind:'output',action:'added'},
    {kind:'output',action:'updated',count:17496}]) {
    assert(check({...base,...e}));
    assert(!check({...base,...e,detail:'x'}));
    assert(!check({...base,...e,v:2}));
  }
  assert(!check({...base,kind:'heartbeat',tokens:1}));
  assert(!check({...base,kind:'output',action:'added',count:0}));
});

test('monitoring paths are unique and cover every module', () => {
  const paths = new Set();
  for (const [name, spec] of Object.entries(modules)) {
    assert.match(name, /^[a-z][a-z0-9-]{0,31}$/);
    assert(['snapshot', 'events'].includes(spec.mode));
    for (const path of [spec.path, ...spec.aliases ?? []]) {
      assert(!paths.has(path), 'Duplicate path ' + path);
      paths.add(path);
    }
  }
  checkModules('.', paths);
});

function checkModules(root, paths) {
  const shared = new Set(['backend/status', 'backend/skills', 'backend/harness']);
  for (const parent of ['backend', 'backend/pipelines', 'backend/agents', 'backend/api',
    'backend/pipelines/news', 'backend/pipelines/campus', 'backend/social', 'scripts']) {
    const folder = join(root, parent);
    if (!existsSync(folder)) continue;
    for (const entry of readdirSync(folder, {withFileTypes:true})) {
      if (!entry.isDirectory() || entry.name.startsWith('.') ||
          ['node_modules', '__pycache__', 'data'].includes(entry.name)) continue;
      const path = parent + '/' + entry.name;
      if (shared.has(path) || ['backend/agents', 'backend/pipelines'].includes(path)) continue;
      assert(paths.has(path), 'Register ' + path + ' in backend/status/modules.json');
    }
  }
}

// A checked-in album release is static. A script or a new subtree needs review.
function checkArchives(folder, prefix = '') {
  for (const entry of readdirSync(folder, {withFileTypes:true})) {
    const name = prefix + entry.name;
    if (entry.isDirectory()) {
      assert.match(name, /^campus-release(?:\/Q[1-9]\d*)?$/, 'Unexpected archive directory ' + name);
      checkArchives(join(folder, entry.name), name + '/');
    } else {
      assert(entry.isFile() && /^campus-release\/(?:(?:release-manifest|Q[1-9]\d*)\.json|Q[1-9]\d*\/[a-f0-9]{64}\.webp)$/.test(name),
        'Unexpected archive file ' + name);
    }
  }
}

function checkTopLevel(root) {
  const structure = new Set(['backend','frontend','contracts','infra','docs','tests','scripts',
    'data','dist','node_modules','test-results','__pycache__','baseline','qa','reports','samples',
    'db','schemas','public','src']);
  const paths = new Set(Object.values(modules).flatMap(m => [m.path, ...m.aliases ?? []]));
  for (const entry of readdirSync(root, {withFileTypes:true})) {
    if (entry.name === 'archives') {
      assert(entry.isDirectory(), 'Expected static archives directory');
      checkArchives(join(root, entry.name));
    } else if (entry.isDirectory() && !entry.name.startsWith('.') && !structure.has(entry.name)) {
      assert(paths.has(entry.name), 'Register ' + entry.name);
    }
  }
}

test('top level jobs have a registered path', () => checkTopLevel('.'));

test('model adapters belong to sampled pipelines and new jobs still need registration', t => {
  for (const domain of ['news', 'campus']) {
    assert.equal(modules[domain].mode, 'snapshot');
    assert(modules[domain].aliases.includes('backend/agents/' + domain));
  }
  const root = mkdtempSync(join(tmpdir(), 'status-registry-'));
  t.after(() => rmSync(root, {recursive:true, force:true}));
  const release = join(root, 'archives', 'campus-release');
  mkdirSync(release, {recursive:true});
  writeFileSync(join(release, 'Q1.json'), '{}');
  checkTopLevel(root);
  mkdirSync(join(root, 'backend', 'agents', 'unregistered'), {recursive:true});
  assert.throws(() => checkModules(root, new Set()), /Register backend\/agents\/unregistered/);
  writeFileSync(join(release, 'worker.py'), '');
  assert.throws(() => checkTopLevel(root), /Unexpected archive file/);
  rmSync(join(release, 'worker.py'));
  mkdirSync(join(root, 'unregistered'));
  assert.throws(() => checkTopLevel(root), /Register unregistered/);
});

test('online and batch producers accept typed events', () => {
  for (const name of ['wiki','pipeline','gaokao','research','ranking','wikidata','graph',
    'publication','website-collection','profiles','news-aggregate','social-accounts','social-media','video']) {
    assert.equal(modules[name]?.mode, 'events', name);
  }
});
