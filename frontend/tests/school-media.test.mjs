import assert from 'node:assert/strict';
import test from 'node:test';
import { accounts, videos, duration } from '../src/lib/school-media.ts';

const qid = 'Q1';
const account = {platform:'youtube',account_id:'UCexample',name:'Example',url:'https://www.youtube.com/@example'};
const single = {kind:'single',platform:'youtube',id:'aaaaaaaaaaa',title:'Original',url:'https://www.youtube.com/watch?v=aaaaaaaaaaa',embeddable:true};
const course = {...single,kind:'series',id:'PL_example'};
const feed = items=>videos({qid,items},qid,'zh','');

test('media fails closed on foreign schools, unsafe links and nonpublic records',()=>{
  for (const field of [null, 1, [], {}, {platform:'unknown'}, {platform:'__proto__'}, {url:'https://youtube.com.evil.example/a'},
    {url:'https://youtube.com@evil.example/a'}, {url:'https://evil.example@youtube.com/a'}, {url:'http://youtube.com/a'},
    {url:'javascript:alert(1)'}, {url:'https://youtube.com/redirect?q=foo'}, {status:'candidate'}, {status:'conflict'},
    {status:'inactive'}, {status:'rejected'}, {approved:false}, {verified:false}, {authorized:false},
    {public:false}, {expires_at:'2001-01-01T00:00:00Z'}, {is_primary:false}]) {
    const bad = item => field && Object.keys(field).length ? {...item,...field} : field;
    assert.deepEqual(accounts({qid,accounts:[bad(account)]},qid),[]);
    assert.deepEqual(feed([bad(single)]),[]);
  }
  assert.deepEqual(accounts({qid,accounts:[account,account]},qid),[account]);
  assert.deepEqual(accounts({qid,accounts:[account]},'Q2'),[]);
  assert.deepEqual(videos({qid,items:[single]},'Q2','en',''),[]);
});

test('only valid published dates, durations and approved image hosts reach the cards',()=>{
  const [v] = feed([{...single,published_at:'bad',duration_seconds:-3,thumbnail_url:'https://example.org/t.jpg',
    translations:{zh:{title:'中文标题'}},language:'en'}]);
  assert.equal(v.published,undefined);
  assert.equal(v.image,undefined);
  assert.equal(v.duration,undefined);
  assert.equal(v.translation,'中文标题');
  assert.equal(v.title,'Original');
  assert.equal(v.language,'en');
  assert.equal(duration(65),'1:05');
  assert.equal(duration(3602),'1:00:02');
  assert.equal(feed([{...single,embeddable:'true'}])[0].player,undefined);
  assert.equal(feed([course])[0].player,undefined);
  assert.equal(feed([single])[0].player,'https://www.youtube-nocookie.com/embed/aaaaaaaaaaa?autoplay=0');
});

test('series validates identity and platform, preserves part order and decimal cid',()=>{
  const series = {...course,platform:'bilibili'};
  const episodes = [2,1].map(part=>({...single,platform:'bilibili',url:'https://www.bilibili.com/video/BV1234567890',
    id:'BV1234567890',part,cid:'900719925474099'+part,embeddable:part===2}));
  const load = fields=>videos({qid,...series,episodes,...fields},qid,'ja','',series);
  for (const bad of [{qid:'Q2'},{id:'bad'},{platform:'youtube'},{episodes:[single,course]}]) assert.deepEqual(load(bad),[]);
  const [a,b] = load({});
  assert.match(a.player,/autoplay=0&page=2&cid=9007199254740992$/);
  assert.match(b.url,/\?p=1$/);
  assert.equal(b.player,undefined);
});
