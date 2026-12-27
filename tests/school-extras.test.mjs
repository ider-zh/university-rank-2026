import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync, mkdtempSync, writeFileSync, mkdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import Ajv from 'ajv';
import sharp from 'sharp';
import { approvedRows, courseCards, parseProjection, personBio, validIndex, validCover } from '../src/lib/school-extras.mjs';
import { validateExtras } from '../scripts/validate-school-extras.mjs';

const qid = 'Q13371';
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const school = {school_qid:qid, school_verified:true};
const row = { ...school, id:'sample', platform:'coursera', url:'https://www.coursera.org/learn/sample',
  locales:{zh:{reviewed:true,title:'示例标题'}} };
const person = { ...school, person_qid:'Q214969', name_en:'Willard Van Orman Quine', identity_verified:true,
  locales:{en:{reviewed:true,bio:'Test sentence.'}} };
const packet = {schema_version:1, qid, publication:'approved', courses:[row], people:[person]};
const courses = (...courses) => approvedRows({...packet,courses},qid).courses;

test('raw index and school packets reject repeated properties at any nesting depth after unescaping', () => {
  const parse = source => parseProjection(Buffer.from(source));
  for (const json of ['{"Q1":"a","Q1":"b"}','{"rows":[{"title":"a","title":"b"}]}',
    '{"locales":{"en":{"ti\\u0074le":"a","title" : "b"}}}', '{"a":1,"\\u0061":2}']) {
    assert.throws(() => parse(json), /Repeated property/);
  }
  const rows = [{title:'a "title": }'},{title:'b'}];
  assert.deepEqual(parse(JSON.stringify(rows)), rows);
  assert.throws(() => parse('{"a":1'), SyntaxError);
});

test('only a valid approved envelope can select rows for the current school', () => {
  const schema = new Ajv().compile(JSON.parse(readFileSync('schemas/school-extras-v1.schema.json','utf8')));
  assert.ok(schema(packet));
  const index = {schema_version:1,by_qid:{[qid]:sha(JSON.stringify(packet))}};
  assert.ok(schema(index) && validIndex(index));
  for (const bad of [null, {}, {...index,by_qid:{Q1:'abc'}}, {...index,by_qid:{Q0:index.by_qid[qid]}},
    {...index,internal:1}, {...index,schema_version:'1'}]) assert.equal(validIndex(bad), false);
  for (const patch of [{qid:'Q1'}, {publication:'pending'}, {schema_version:2}, {source:'extra'}, {people:{}},
    {courses:Array(31).fill(row)}]) assert.deepEqual(approvedRows({...packet,...patch},qid), {people:[], courses:[]});
  for (const patch of [{school_qid:'Q1'},{school_verified:false},{evidence:{}},{id:'../x'}, {locales:{}},
    {locales:{zh:{reviewed:false,title:'示例标题'}}}]) assert.equal(courses({...row,...patch}).length,0);
  for (const title of ['','汉字\n换行','<img>测试','待续…','课程\u202e名称','https://example.org/标题','Example']) {
    assert.equal(courses({...row,locales:{zh:{reviewed:true,title}}}).length,0);
  }
});

test('exact course landing routes only, no platform confusion, duplicate winners or unsafe URLs', () => {
  const edx = {...row,id:'two',platform:'edx',url:'https://www.edx.org/learn/math/sample'};
  assert.deepEqual(courses(edx,row), [edx,row]);
  assert.deepEqual(courses(row,row,edx), [edx]);
  assert.deepEqual(courses(row,{...row,id:'another'}), []);
  assert.deepEqual(courses(row,{...edx,id:row.id}), []);
  const mit = {...row,platform:'mit_ocw',url:'https://ocw.mit.edu/courses/sample/'};
  assert.equal(courses(mit).length,0);
  assert.equal(approvedRows({...packet,qid:'Q49108',courses:[{...mit,school_qid:'Q49108'}]},'Q49108').courses.length,1);
  for (const url of ['javascript:alert(1)','http://www.coursera.org/learn/sample','https://www.coursera.org.evil/learn/sample',
    'https://a@www.coursera.org/learn/sample','https://www.coursera.org:443/learn/sample','https://www.coursera.org/search',
    'https://www.coursera.org/learn/../x',edx.url,row.url+'%2f',row.url+'?src=test',row.url+'#x',row.url+'\n',row.url+'/video/1']) {
    assert.equal(courses({...row,url}).length,0,url);
  }
  assert.deepEqual(courseCards(courses(row),qid,'ja'),[]);
  for (const cover of [{sha256:'a'.repeat(64),license:'CC-BY',approved:true},{url:'https://example.org/photo'},
    {sha256:'a'.repeat(64),license:'owned',approved:false},null]) {
    assert.equal(validCover(cover),false);
    assert.equal(courseCards(courses({...row,cover}),qid,'zh')[0].image,'');
  }
});

test('legacy platform routes distinguish Chinese course pages and whole YouTube playlists', () => {
  const valid = {
    icourse163: 'https://www.icourse163.org/course/DEMO-1234567890',
    chinaooc: 'https://www.chinaooc.com.cn/course/' + 'a'.repeat(24),
    youtube: 'https://www.youtube.com/playlist?list=PL' + 'a'.repeat(32),
  };
  for (const [platform,url] of Object.entries(valid)) {
    assert.equal(courses({...row,platform,url}).length,1);
    for (const bad of [url+'#',url+'&v=1',url+'?from=x',url+'/1','#','https://www.youtube.com/watch?v=abc']) {
      assert.equal(courses({...row,platform,url:bad}).length,0);
    }
  }
  assert.equal(courses({...row,platform:'chinaooc',url:valid.youtube}).length,0);
  const pku = {...row,platform:'icourse163',url:valid.icourse163.replace('DEMO','PKU')};
  assert.equal(courses(pku).length,0);
  assert.equal(approvedRows({...packet,qid:'Q16952',courses:[{...pku,school_qid:'Q16952'}]},'Q16952').courses.length,1);
});

test('person, ownership, identity and specific locale are required, never default to legacy English', () => {
  const member = {id:person.person_qid,names:{en:person.name_en},description:'Source description'};
  const notes = (...people) => approvedRows({...packet,people},qid).people;
  assert.equal(personBio(notes(person),member,'en'),'Test sentence.');
  assert.equal(personBio(notes(person),member,'ja'),'');
  assert.equal(personBio(notes(), member, 'en'),'');
  assert.equal(personBio(notes(person),{...member,description:'Test sentence.'},'en'),'Test sentence.');
  assert.equal(personBio(notes(person,person),member,'en'),'');
  for (const patch of [{identity_verified:false},{person_qid:'Q1'},{school_qid:'Q1'},{school_verified:false},
    {name_en:'Different'},{locales:{en:{bio:'Test',reviewed:false}}}]) {
    assert.equal(personBio(notes({...person,...patch}),member,'en'),'');
  }
});

test('read-only preflight checks the exact tree, current roster, approved WebP and raw bytes', async t => {
  const dir = mkdtempSync(join(tmpdir(),'unirank-extras-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const image = await sharp({create:{width:120,height:60,channels:3,background:'#eef1f1'}}).webp().toBuffer();
  const cover = {sha256:sha(image),license:'owned',approved:true};
  const file = join(dir,'covers',qid,cover.sha256+'.webp');
  mkdirSync(join(dir,'covers',qid),{recursive:true});
  writeFileSync(file,image);
  const bytes = JSON.stringify({...packet,courses:[{...row,cover}]});
  const hash = sha(bytes);
  const location = join(dir,qid+'-'+hash+'.json');
  writeFileSync(location,bytes);
  writeFileSync(join(dir,'index.json'),JSON.stringify({schema_version:1,by_qid:{[qid]:hash}}));
  assert.equal((await validateExtras(location,true)).sha256,hash);
  assert.deepEqual(await validateExtras(dir),{schools:1,courses:1,bios:1});
  const repeated = bytes.replace('"title":','"ti\\u0074le":"other","title":');
  const changed = sha(repeated);
  const duplicateEntry = join(dir,qid+'-'+changed+'.json');
  writeFileSync(duplicateEntry,repeated);
  await assert.rejects(validateExtras(duplicateEntry,true),SyntaxError);
  writeFileSync(join(dir,'index.json'),JSON.stringify({schema_version:1,by_qid:{[qid]:changed}}));
  await assert.rejects(validateExtras(dir),SyntaxError);
  writeFileSync(join(dir,'index.json'),'{"schema_version":1,"by_qid":{"Q13371":"'+hash+'","Q13371":"'+hash+'"}}');
  await assert.rejects(validateExtras(dir),SyntaxError);
  writeFileSync(join(dir,'index.json'),JSON.stringify({schema_version:1,by_qid:{[qid]:hash}}));
  writeFileSync(file,'bad');
  await assert.rejects(validateExtras(dir),/Cover digest/);
  writeFileSync(file,image);
  writeFileSync(join(dir,'candidate.json'),'{}');
  await assert.rejects(validateExtras(dir),/Unexpected/);
  writeFileSync(location,bytes+' ');
  await assert.rejects(validateExtras(dir),/Digest mismatch/);
  writeFileSync(location,JSON.stringify({...packet,people:[{...person,name_en:'Wrong'}]}));
  await assert.rejects(validateExtras(location,true),/Unknown person/);
});
