import assert from 'node:assert/strict';
import test from 'node:test';
import { accounts, videos, duration, universityArticles, selectedPosts } from '../src/lib/school-media.ts';

const qid = 'Q1';
const account_id = 'UC'+'a'.repeat(22);
const account = {platform:'youtube',account_id,name:'Example',url:'https://www.youtube.com/channel/'+account_id};
const single = {kind:'single',platform:'youtube',account_id,id:'aaaaaaaaaaa',title:'Original',url:'https://www.youtube.com/watch?v=aaaaaaaaaaa',embeddable:true};
const course = {...single,kind:'series',id:'PL_example'};
const feed = items=>videos({qid,items},qid,'zh','',[account]);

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
  assert.deepEqual(videos({qid,items:[single]},'Q2','en','',[account]),[]);
});

test('only valid published dates, durations and approved image hosts reach the cards',()=>{
  const [v] = feed([{...single,published_at:'bad',duration_seconds:-3,thumbnail_url:'https://example.org/t.jpg',
    translations:{zh:{title:'中文标题'}},language:'en'}]);
  assert.equal(v.published,undefined);
  assert.equal(v.image,undefined);
  assert.equal(v.duration,undefined);
  assert.equal(v.translation,'中文标题');
  assert.equal(v.title,'Original');
  const cover = 'https://wsrv.nl/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg';
  assert.equal(feed([{...single,thumbnail_url:cover}])[0].image,cover);
  assert.equal(feed([{...single,thumbnail_url:'https://wsrv.nl.evil.example/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg'}])[0].image,undefined);
  assert.equal(feed([{...single,thumbnail_url:'http://wsrv.nl/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg'}])[0].image,undefined);
  assert.equal(feed([{...single,thumbnail_url:'https://user:pw@wsrv.nl/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg'}])[0].image,undefined);
  assert.equal(v.language,'en');
  assert.equal(duration(65),'1:05');
  assert.equal(duration(3602),'1:00:02');
  assert.equal(feed([{...single,embeddable:'true'}])[0].player,undefined);
  assert.equal(feed([course])[0].player,undefined);
  assert.equal(feed([single])[0].player,'https://www.youtube-nocookie.com/embed/aaaaaaaaaaa?autoplay=0');
});

test('series validates identity and platform, preserves part order and decimal cid',()=>{
  const series = {...course,platform:'bilibili',account_id:'123',accountId:'123'};
  const episodes = [2,1].map(part=>({...single,platform:'bilibili',account_id:'123',url:'https://www.bilibili.com/video/BV1234567890',
    id:'BV1234567890',part,cid:'900719925474099'+part,embeddable:part===2}));
  const load = fields=>videos({qid,...series,episodes,...fields},qid,'ja','',[{platform:'bilibili',account_id:'123'}],series);
  for (const bad of [{qid:'Q2'},{id:'bad'},{platform:'youtube'},{episodes:[single,course]}]) assert.deepEqual(load(bad),[]);
  const [a,b] = load({});
  assert.match(a.player,/autoplay=0&page=2&cid=9007199254740992$/);
  assert.match(b.url,/\?p=1$/);
  assert.equal(b.player,undefined);
});

test('only a unique current primary account may supply media',()=>{
  assert.deepEqual(accounts({qid,accounts:[{...account,active:null}]},qid),[account]);
  const other = 'UC'+'b'.repeat(22);
  for (const a of [[], [account,{...account,account_id:other,url:'https://www.youtube.com/channel/'+other}],
    [{...account,withdrawn:true}],[{...account,active:false}],[{...account,signed_off:false}],[{...account,account_id:other}]]) {
    const owners = accounts({qid,accounts:a},qid);
    assert.deepEqual(owners,[]);
    assert.deepEqual(videos({qid,items:[single]},qid,'en','',owners),[]);
  }
  assert.deepEqual(feed([{...single,account_id:other}]),[]);
});

test('Atom is a channel-bound external video with a real publication instant',()=>{
  const atom={...single,source_kind:'youtube_atom',published_at:'2024-03-06T02:00:00Z'};
  const [a]=feed([atom]);
  assert.equal(a.externalOnly,true);
  assert.equal(a.player,undefined);
  assert.equal(a.duration,undefined);
  assert.equal(a.image,undefined);
  for(const bad of [{channel_id:'other'}, {account_id:'other'}, {title:''}, {published_at:null}, {published_at:'2024-03-06'},
    {published_at:'2024-02-30T01:00:00Z'}, {id:'aaaaaaaaaab'}, {url:atom.url+'&next=other'}, {source_kind:'untrusted'}])
    assert.deepEqual(feed([{...atom,...bad}]),[]);
  for (const pair of [[atom,single],[single,atom]]) {
    assert.equal(feed(pair).length,1);
    assert.match(feed(pair)[0].player,/autoplay=0/);
  }
});

test('university articles require the exact approved evidence tuple and date',async()=>{
  const qid='Q39913';
  const url='https://www.snu.ac.kr/snunow/press?bbsidx=146226&md=v';
  const post={...single,account_id:'UCJ_3L5ElVq7fI0AAB91tfng',source_kind:'university_article',url,id:'LcZMk_73fzA',
    published_at:null,published_date:'2024-03-06',embeddable:false};
  const parse=(fields={},id=qid)=>universityArticles({qid:id,items:[{...post,...fields}]},id,'en');
  const [article]=await parse();
  assert.equal(article.date,'2024-03-06');
  assert.equal(article.url,url);
  assert.deepEqual(await parse({},'Q1'),[]);
  for (const bad of [{qid:'Q1'},{platform:'bilibili'},{account_id},{kind:'series'},{embeddable:true},{published_at:'2024-03-06T00:00:00Z'},
    {published_date:'2024-03-07'},{published_date:null},{id:single.id},{withdrawn:true},{is_primary:false},{status:'candidate'}])
    assert.deepEqual(await parse(bad),[]);
  for (const bad of [url.replace('https','http'),url.replace('www','bad@www'),url.replace('.kr','.kr:8443'),url.replace('.kr','.kr.attacker.invalid'),
    url.replace('press','redirect'),url.replace('146226','146227'),url+'#frag',url+'&next=bad',url+'\n',single.url])
    assert.deepEqual(await parse({url:bad}),[]);
});

test('university picks are ordered external links with no inferred dates or episode totals',async()=>{
  const qid='Q39913';
  const feature={kind:'series',source_kind:'university_article',platform:'youtube',account_id:'UCJ_3L5ElVq7fI0AAB91tfng',
    title:'SNU Catch',id:'PLXY68w-grSxuuZTVuHufEYzLlV0pHzDDc',published_at:null,published_date:'2022-11-07',
    url:'https://en.snu.ac.kr/snunow/snu_media/news?bbsidx=138633&md=v',selected_count:4,episode_count:null,embeddable:false};
  const posts = fields=>universityArticles({qid,items:[{...feature,...fields}]},qid,'en');
  const [article]=await posts({});
  assert.equal(article.date,feature.published_date);
  for (const bad of [{selected_count:3},{episode_count:4},{url:'https://people.snu.ac.kr/69/10'},{public:false},{authorized:false}])
    assert.deepEqual(await posts(bad),[]);
  const episodes=['t6wRxOufGhs','-aokUzG0XWY','IL1DmJIP1hI','fAvaeFpk8Bw'].map(id=>({
    ...single,id,account_id:feature.account_id,url:'https://www.youtube.com/watch?v='+id,embeddable:false}));
  const picks = fields=>selectedPosts({qid,...feature,episodes,...fields},qid,article,'ja');
  const links=await picks({});
  assert.deepEqual(links.map(p=>p.url),episodes.map(p=>p.url));
  assert(links.every(p=>!('player' in p || 'duration' in p || 'published' in p)));
  for (const bad of [{qid:'Q1'},{episodes:episodes.slice(1)},{episodes:episodes.toReversed()},{expires_at:'2020-01-01T00:00:00Z'}])
    assert.deepEqual(await picks(bad),[]);
  for (const bad of [{url:feature.url},{withdrawn:true},{account_id:'other'},{public:false},{authorized:false}])
    assert.deepEqual(await picks({episodes:[{...episodes[0],...bad},...episodes.slice(1)]}),[]);
});
