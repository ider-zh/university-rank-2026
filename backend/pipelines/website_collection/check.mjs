// Validate every school, then derive both projections independently of Python.
import Ajv2020 from 'ajv/dist/2020.js';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import assert from 'node:assert/strict';

const read = file => readFileSync(join(process.argv[2], file),'utf8');
const spec = name => JSON.parse(readFileSync(new URL('../../../contracts/'+name,import.meta.url)));
const schema = spec('website-collection-v1.schema.json');
const platforms = spec('website-collection-fields-v1.json').fields.social_accounts.platforms;
const ajv = new Ajv2020({strictTypes:false,strictRequired:false});
ajv.addFormat('date-time', s => Number.isFinite(Date.parse(s))
  && new Date(s).toISOString()===s.replace('Z','.000Z'));
const validate = ajv.compile(schema);
const seen = new Set(), active = new Map(), owners = new Map();
const expected = {public:{}, preview:{}};
for(const line of read('social_accounts.jsonl').trim().split('\n')){
  const row = JSON.parse(line), q = row.qid;
  assert(validate(row),q+' '+ajv.errorsText(validate.errors));
  assert(!seen.has(q));
  seen.add(q);
  const local = new Set();
  for (const a of row.social_accounts){
    const {platform, canonical_url} = a;
    const spec = platforms[platform];
    const key = a.account_id ? 'account_id' : 'handle';
    assert.equal(canonical_url,spec[key]+a[key]);
    assert(!local.has(canonical_url));
    local.add(canonical_url);
    if(!owners.has(canonical_url)) owners.set(canonical_url,new Set());
    owners.get(canonical_url).add(q);
    for (const e of a.evidence){
      if(e.source_kind==='wikidata'){
        assert.equal(e.url,'https://www.wikidata.org/wiki/'+q);
        assert.equal(e.locator,spec.wikidata);
        assert.equal(e.observed_value,a[key]);
      }
    }
    if(a.verification_status==='conflict') continue;
    assert.equal(a.verification_status,'candidate','no human approvals provided');
    assert(!active.has(canonical_url),'shared candidate');
    active.set(canonical_url,q);
    if(a.scope==='institution'){
      assert(a.evidence.some(e=>e.source_kind==='official-html' && e.observed_value===canonical_url));
      (expected.preview[q]??=[]).push({platform,canonical_url});
    }
  }
}
assert.equal(seen.size,9696);
for(const url of active.keys()) assert.equal(owners.get(url).size,1,'incomplete cross-school freeze');
for(const [mode, by_qid] of Object.entries(expected)){
  assert.deepEqual(JSON.parse(read('social-'+mode+'.json')),{schema_version:1, by_qid});
}
console.log('Verified',seen.size,'records and both projections.');
