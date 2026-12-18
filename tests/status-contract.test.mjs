import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync, existsSync } from 'node:fs';
import Ajv from 'ajv';
const json = path => JSON.parse(readFileSync(path));
const modules = json('backend/status/modules.json');
const check = new Ajv().compile(json('schemas/status-v1.json'));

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

test('each new module has a monitoring registration', () => {
  const integrated = ['backend/news','scripts/news','scripts/campus'].every(existsSync);
  for (const name of ['wiki','pipeline','gaokao']) {
    assert.equal(modules[name]?.mode, 'events', 'Register '+name+' as events');
  }
  const all = Object.values(modules).flatMap(m=>[m.path,...m.aliases??[]]);
  const paths = new Set(all);
  assert.equal(all.length,paths.size);
  assert.deepEqual([modules.wiki.path,...modules.wiki.aliases],['scripts/wiki','wiki-extract']);
  if (integrated) {
    for (const entry of readdirSync('.',{withFileTypes:true})) {
      if (entry.isDirectory() && !entry.name.startsWith('.') &&
          !['backend','data','docs','public','reports','schemas','scripts','src','tests','dist',
            'archives','node_modules','test-results','functions','__pycache__'].includes(entry.name))
        assert(paths.has(entry.name), 'Register '+entry.name);
    }
  }
  for (const parent of ['backend','scripts']) {
    if (!existsSync(parent)) continue;
    for (const entry of readdirSync(parent,{withFileTypes:true})) {
      if (!entry.isDirectory() || ['__pycache__','status','node_modules'].includes(entry.name)) continue;
      const path = parent+'/'+entry.name;
      assert(paths.has(path), 'Register '+path+' in backend/status/modules.json');
    }
  }
  for (const [name,{path,mode}] of Object.entries(modules)) {
    assert.match(name,/^[a-z][a-z0-9-]{0,31}$/);
    assert(['snapshot','events'].includes(mode));
    if (integrated && mode==='snapshot') assert(existsSync(path), 'Missing snapshot path '+path);
  }
});
