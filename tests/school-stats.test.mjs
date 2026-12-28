import test from 'node:test';
import assert from 'node:assert/strict';
import Ajv from 'ajv';
import { readFileSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createHash } from 'node:crypto';
import { statsRows, examScales, teaching, costs, rates } from '../src/lib/school-stats.mjs';
import { validateStats } from '../scripts/validate-school-stats.mjs';

const id = 'Q13371';
const scope = { school_qid:id, reviewed:true, year:2016 };
const row = { ...scope, kind:'admission', value:0 };
const doc = (...rows) => ({ qid:id, schema_version:1, school_verified:true, publication:'approved', rows });
const visible = (...rows) => statsRows(doc(...rows),id).length;
const cip = 'HOMELAND SECURITY, LAW ENFORCEMENT, FIREFIGHTING AND RELATED PROTECTIVE SERVICES.';
const label = {zh:'专业名称',en:cip,ja:'専攻名称'};
const item = {label,value:50};
const group = {...scope,kind:'majors',denominator:6,items:[item]};

test('draft-07 structural packet matches both distributions and the empty index', () => {
  const schema = new Ajv().compile(JSON.parse(readFileSync('schemas/school-stats-v1.schema.json','utf8')));
  assert.ok(schema({schema_version:1,by_qid:{}}));
  assert.ok(schema(doc(row,group,{...group,kind:'students',items:[{label,count:1}]})));
  assert.ok(!schema(doc({...group,items:[item,{label,count:1}]})));
  assert.ok(!schema(doc({...group,items:[{label:{...label,en:'x'.repeat(121)},count:1}]})));
});

test('only a single approved school with distinct reviewed rows and valid observation windows', () => {
  for (const patch of [{qid:'Q1'},{schema_version:2},{school_verified:1},{publication:'pending'},{internal:'memo'},{rows:[]}]) {
    assert.deepEqual(statsRows({...doc(row),...patch},id),[]);
  }
  for (const patch of [{kind:'unknown'}, {school_qid:'Q1'}, {reviewed:1}, {n:0}, {year:null}, {year:2999},
    {year:'2018'}, {year:new Date().getUTCFullYear()-4,kind:'graduation_6'}, {value:null}, {value:'0'},
    {value:-1}, {value:101}, {value:Infinity}, {value:0.00001}, {status:'review'}]) {
    assert.equal(visible({...row,...patch}),0);
  }
  assert.equal(visible(row,row),0);
  for (const kind of [...rates,...teaching,...costs]) assert.equal(visible({...row,kind,value:12.55}),1,kind);
  assert.equal(visible({...row,kind:'annual_cost',value:0.123}),0);
  assert.equal(visible({...row,kind:'student_faculty'}),0);
  assert.equal(visible({...row,kind:'retention_pt4',value:100.0001}),0);
  assert.equal(visible(row,{...row,kind:'net_price'}),2);
});

test('each test has independent percentile bounds, equal endpoints work and sections never produce a total', () => {
  for (const [kind,[p25,p75]] of Object.entries(examScales)) {
    const exam = {...scope,kind,p25,p75,n:12};
    assert.equal(visible(exam),1);
    assert.equal(visible({...exam,p75:p25}),1);
    for (const patch of [{p25:p25-1},{p75:p75+1},{p25:p25+.5},{p25:p75,p75:p25},{p25:null},{n:-1},{max:1600}]) {
      assert.equal(visible({...exam,...patch}),0);
    }
  }
  const exam = {...scope,p25:300,p75:420};
  const rows = statsRows(doc({...exam,kind:'sat_math'},{...exam,kind:'sat_erw'}),id);
  assert.deepEqual(rows.map(x=>x.kind),['sat_erw','sat_math']);
});

test('distribution denominators, precise sums, disclosure states and full-length translated labels', () => {
  const set = items => visible({...group,items});
  const one = n => ({label:{zh:'中文'+n,en:'Test '+n,ja:'日本語'+n},count:1});
  const six = Array.from({length:6},(_,i)=>one(i));
  assert.equal(set(six),1); // 6 × 16.6667% rounds above 100%.
  assert.equal(set(six.map(({label})=>({label,value:16.6667}))),0);
  assert.equal(set([...six,one(7)]),0);
  assert.equal(set([one(1),{...one(2),count:null},{...one(3),count:0}]),1);
  assert.equal(set([item,one(2)]),0);
  assert.equal(set([{...item,count:3}]),0);
  assert.equal(set([{label,count:2.4}]),0);
  assert.equal(set([item,item]),0);
  assert.equal(set([{label,value:null}]),0);
  assert.equal(visible({...group,denominator:0}),0);
  assert.equal(visible(group),1);
  assert.equal(set([{label:{...label,en:'X'.repeat(120)},value:0}]),1);
  for (const en of ['X'.repeat(121),'<svg>','hello…','UNITID 1','http://example.org','A\nB']) {
    assert.equal(set([{label:{...label,en},value:50}]),0);
  }
});

test('read-only check pins the US catalog, entry and raw index to one exact tree', async t => {
  const tmp = mkdtempSync(join(tmpdir(),'school-stats-'));
  t.after(()=>rmSync(tmp,{recursive:true,force:true}));
  const body = JSON.stringify(doc(row));
  const hash = createHash('sha256').update(body).digest('hex');
  const file = join(tmp,id+'-'+hash+'.json');
  const index = join(tmp,'index.json');
  const list = JSON.stringify({schema_version:1,by_qid:{[id]:hash}});
  writeFileSync(file,body);
  writeFileSync(index,list);
  assert.equal((await validateStats(file,true)).sha256,hash);
  assert.deepEqual(await validateStats(tmp),{schools:1,rows:1});
  writeFileSync(index,list.replace('"Q13371":','"Q13371":"bad","Q13371":'));
  await assert.rejects(validateStats(tmp),SyntaxError);
  writeFileSync(index,list);
  writeFileSync(file,body+' ');
  await assert.rejects(validateStats(tmp),/digest/);
  writeFileSync(file,body.replace('"value":','"v\\u0061lue":1,"value":'));
  await assert.rejects(validateStats(file,true),SyntaxError);
  writeFileSync(file,body.replaceAll(id,'Q16952'));
  await assert.rejects(validateStats(file,true));
  writeFileSync(file,body);
  writeFileSync(join(tmp,'private.json'),'{}');
  await assert.rejects(validateStats(tmp));
});
