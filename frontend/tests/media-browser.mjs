import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { mkdir, readFile } from 'node:fs/promises';

const accounts = Object.entries({
  youtube:'www.youtube.com/channel/UCaaaaaaaaaaaaaaaaaaaaaa',bilibili:'space.bilibili.com/12345',facebook:'www.facebook.com/example',
  instagram:'www.instagram.com/example',x:'x.com/example',weibo:'weibo.com/u/12345',
}).map(([platform,path])=>({platform,account_id:path.split('/').at(-1),name:'Example University',url:'https://'+path}));
const sample = {kind:'single',platform:'youtube',title:'Campus tour',language:'en',account_id:accounts[0].account_id,
  id:'aaaaaaaaaaa',url:'https://www.youtube.com/watch?v=aaaaaaaaaaa',duration_seconds:125,embeddable:true};
const part = {...sample,platform:'bilibili',account_id:'12345',id:'BV1234567890',url:'https://www.bilibili.com/video/BV1234567890',language:'zh'};
const series = {...part,kind:'series',id:'course_1',episode_count:2,title:'建筑与城市'};
const episodes = [1,2].map(n=>({...part,part:n,cid:String(101+n),title:n===1?'图书馆':'音乐厅'}));
const items = [sample,series,{...sample,title:'Commencement',id:'bbbbbbbbbbb',url:'https://www.youtube.com/watch?v=bbbbbbbbbbb',embeddable:false},
  {...part,title:'艺术节',duration_seconds:3603},{...sample,title:'Archive',id:'ccccccccccc'}]
  .map((v,i)=>({...v,published_at:'2026-12-2'+(9-i)+'T08:00:00Z',thumbnail_url:'/api/thumbnails/'+i})).reverse();
const status = {state:'ok',schools_total:1000,schools_verified:845,accounts_pending:15,conflicts:2,channels_synced:30,
  channels_due:4,videos_new:22,videos_removed:0,series_count:7,search_used:9,search_limit:100,read_used:421,read_limit:10000,
  agent_calls:17,proxy_fallbacks:null,errors:3,last_success_at:'2026-12-28T18:15:00Z',updated_at:'2026-12-28T19:00:00Z'};

export function mediaFixture(origin) {
  return {
    mode:'off', players:[], series:0,
    handle(request,url) {
      const path = url.pathname;
      if (['www.youtube-nocookie.com','player.bilibili.com'].includes(url.hostname)) {
        this.players.push(url.href);
        return request.respond({contentType:'text/html',body:'<!doctype html><title>Fixture</title>'});
      }
      if (this.mode==='off') return;
      const headers = {'access-control-allow-origin':origin,'cache-control':'no-store'};
      const reply = (data,code=200)=>request.respond({status:code,headers,contentType:'application/json',body:JSON.stringify(data)});
      if (this.school) {
        const {qid,accounts,items,selection}=this.school;
        if (selection && path==='/api/v1/universities/'+qid+'/video-series/'+selection.id)
          return this.mode==='selection-offline'?reply({},403):reply(selection);
        if (path==='/api/v1/universities/'+qid+'/social') return this.mode==='offline'?reply({},503):reply({qid,accounts});
        if (path==='/api/v1/universities/'+qid+'/videos') return reply({qid,items});
      }
      if (path==='/api/v1/operations') return reply({v:1,time:1798484400,data:{}});
      if (path==='/api/v1/status/social-media') return reply(status);
      if (path.startsWith('/api/thumbnails/')) {
        const colors = ['#497d80','#996049','#46658c','#713b55'];
        const n = Number(path.at(-1));
        if (n===3) return reply({},404);
        return request.respond({headers,contentType:'image/svg+xml',body:
          '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 480 270"><rect width="480" height="270" fill="'+colors[n]+'"/>'+
          '<g fill="#fff" opacity=".25" transform="translate('+n*55+' 25)"><path d="M10 100L180 12L350 100Z"/>'+
          '<path d="M45 110V270M135 110V270M225 110V270M315 110V270" stroke="white" stroke-width="38"/></g></svg>'});
      }
      if (!path.startsWith('/api/v1/universities/Q1/') || path.endsWith('/profile')) return;
      if (this.mode==='missing') return reply({},404);
      if (this.mode==='timeout') return true;
      if (path.endsWith('/social')) return reply({qid:'Q1',accounts:this.mode==='empty'?[]:accounts});
      if (path.endsWith('/videos')) return reply({qid:'Q1',items:this.mode==='empty'?[]:items});
      if (path.endsWith('/video-series/course_1')) {
        this.series++;
        return this.mode==='denied'?reply({},403):reply({qid:'Q1',...series,episodes});
      }
    },
  };
}

export async function checkMedia(page,go,media) {
  const out = process.env.UNIRANK_MEDIA_SCREENSHOTS;
  if (out) await mkdir(out,{recursive:true});
  async function capture(selector,name) {
    if (!out) return;
    const element = await page.waitForSelector(selector);
    if (selector===dialog) return page.screenshot({path:join(out,name+'.png')});
    await element.evaluate(el=>el.scrollIntoView({behavior:'instant',block:'center'}));
    await element.screenshot({path:join(out,name+'.png')});
  }
  const dialog = '#videos dialog[open]';
  const trigger = '#videos li:nth-child(2) > button';
  const close = async()=>{
    await page.keyboard.press('Escape');
    await page.waitForSelector(dialog,{hidden:true});
  };
  media.mode='ready';
  for (const [lang,title,statusTitle,index] of [['zh','学校视频','社交账号与视频','0'],['en','University videos','Social accounts & videos','1'],['ja','大学の動画','SNSアカウントと動画','2']]) {
    for (const width of [1320,390]) {
      const mobile = width===390;
      const name = lang+'-'+width;
      await page.setViewport({width,height:900,hasTouch:mobile,isMobile:mobile});
      const count = media.players.length;
      const requests = media.series;
      await go('/'+lang+'/university/Q1/');
      await page.waitForSelector('#videos li:nth-child(4)');
      await page.waitForSelector('[data-social] button');
      await page.waitForSelector('#news');
      assert.equal(await page.$('[data-alumni]'),null);
      assert.equal(await page.$eval('#videos-title',el=>el.textContent),title);
      assert.equal(await page.$$eval('[data-social] button',els=>els.length),6);
      assert.equal(await page.$$eval('#videos li',els=>els.length),4);
      assert.equal(await page.$eval('#videos',el=>el.previousElementSibling.id),'news');
      assert.equal(await page.$eval('#videos ul',el=>getComputedStyle(el).gridTemplateColumns.split(' ').length),mobile?1:4);
      assert.equal(media.players.length,count);
      assert.equal(media.series,requests);
      assert.equal(await page.$('iframe'),null);
      const first = '[data-social] button';
      if (mobile) await page.tap(first);
      else await page.hover(first);
      await page.waitForSelector('[data-social] a');
      assert.equal(await page.$eval('[data-social] a',a=>a.rel),'noopener noreferrer');
      await capture('.school-cover',name+'-social');
      await page.focus(first);
      await page.keyboard.press('Escape');
      await page.keyboard.press('Enter');
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(()=>document.activeElement.tagName),'A');
      await page.keyboard.press('Escape');
      await capture('#videos',name+'-videos');
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await page.focus('#videos li:first-child > button');
      await page.keyboard.press('Enter');
      await page.waitForSelector(dialog+' iframe');
      assert.match(await page.$eval(dialog+' iframe',el=>el.src),/youtube-nocookie\.com\/embed\/aaaaaaaaaaa\?autoplay=0/);
      await page.$eval(dialog+' iframe',el=>el.dispatchEvent(new Event('error')));
      await page.waitForSelector(dialog+' iframe',{hidden:true});
      assert.match(await page.$eval(dialog+' a',a=>a.href),/youtube\.com\/watch/);
      await close();
      await page.focus(trigger);
      await page.keyboard.press('Enter');
      await page.waitForSelector(dialog+' details button');
      await page.click(dialog+' li:nth-child(2) button');
      await page.waitForSelector(dialog+' iframe[src*="page=2"][src*="cid=103"]');
      assert.match(await page.$eval(dialog+' a',a=>a.href),/\?p=2$/);
      await capture(dialog,name+'-series');
      await close();
      assert(await page.$eval(trigger,el=>el===document.activeElement));
      await page.click('#videos li:nth-child(3) > button');
      await page.waitForSelector(dialog+' a');
      assert.equal(await page.$(dialog+' iframe'),null);
      await close();
      await go('/system/status.html');
      await page.waitForSelector('#social-media');
      await page.select('select',index);
      assert.equal(await page.$eval('#social-media h2',el=>el.textContent),statusTitle);
      assert.match(await page.$eval('#social-media',el=>el.innerText),/2026-12-29 02:15:00/);
      await capture('#social-media',name+'-status');
      console.log('Media passed',name);
    }
  }
  await page.setViewport({width:820,height:900});
  media.mode='denied';
  await go('/en/university/Q1/');
  await page.waitForSelector(trigger);
  assert.equal(await page.$eval('#videos ul',el=>getComputedStyle(el).gridTemplateColumns.split(' ').length),2);
  await page.click(trigger);
  await page.waitForSelector(dialog+' a');
  assert.equal(await page.$(dialog+' iframe'),null);
  await close();
  for (const mode of ['empty','missing','timeout']) {
    media.mode=mode;
    await page.evaluate(()=>window.dispatchEvent(new Event('unirank:refresh')));
    await page.waitForSelector('#videos',{hidden:true});
    await page.waitForSelector('[data-social]',{hidden:true});
    assert(await page.$('#news'));
    assert.equal(await page.$('[data-alumni]'),null);
    if (mode!=='timeout') {
      media.mode='ready';
      await page.evaluate(()=>window.dispatchEvent(new Event('unirank:refresh')));
      await page.waitForSelector(trigger);
    }
  }
  media.mode='off';
}

async function articleSample() {
  const root = process.env.UNIRANK_APPROVED_MEDIA_ROOT;
  if (root) {
    const rows = async file=>(await readFile(join(root,file),'utf8')).trim().split(/\r?\n/).map(s=>JSON.parse(s));
    const digest=createHash('sha256').update(await readFile(join(root,'accounts/agent-255/accounts/accounts.jsonl'))).digest('hex');
    assert.equal(digest,'3dd7fd2ff0b2411b120ef268dd77d6d899c378c71742c6f38584a8e5b7a6cdc3');
    const approved = await rows('accounts/agent-255/accounts/public.jsonl');
    const school = (await rows('video/release-12/videos.jsonl')).find(a=>a.qid==='Q39913');
    const post = school.items.find(v=>v.id==='LcZMk_73fzA');
    assert.equal(approved.length,16);
    assert.equal(new Set(approved.map(a=>a.qid)).size,12);
    assert(approved.some(a=>a.qid===school.qid && a.account_id===post.account_id && a.platform===post.platform));
    assert.deepEqual([post.source_kind,post.kind,post.embeddable,post.published_date,post.published_at],
      ['university_article','single',false,'2024-03-06',null]);
    const [selection] = await rows('video/release-12/series.jsonl');
    assert.equal(selection.qid,school.qid);
    const feature=school.items.find(i=>i.kind==='series');
    for(const item of [post,feature,selection,...selection.episodes]) {
      assert(item.public && item.authorized && Date.parse(item.expires_at)>Date.now());
      assert.equal(item.account_id,post.account_id);
    }
    assert.equal(feature.id,selection.id);
    assert.equal(selection.episodes.length,4);
    return {approved,post,feature,selection};
  }
  const account_id='UCJ_3L5ElVq7fI0AAB91tfng';
  return {approved:[{qid:'Q39913',platform:'youtube',account_id,name:'Example',url:'https://www.youtube.com/channel/'+account_id}],
    post:{platform:'youtube',account_id,id:'LcZMk_73fzA',source_kind:'university_article',title:'Example post',
      url:'https://www.snu.ac.kr/snunow/press?bbsidx=146226&md=v',published_date:'2024-03-06'}};
}

export async function checkArticles(page,go,media,directory,university,profiles,release) {
  const {approved,post,feature,selection} = await articleSample();
  const article = {kind:'single',published_at:null,duration_seconds:null,thumbnail_url:null,embeddable:false,...post};
  const schools = {
    Q39913:['KR','首尔大学','Seoul National University','ソウル大学校'],
    Q13371:['US','哈佛大学','Harvard University','ハーバード大学'],
    Q581046:['JP','福冈大学','Fukuoka University','福岡大学'],
  };
  const out = process.env.UNIRANK_MEDIA_SCREENSHOTS;
  const selector = '#university-articles';
  const count = media.players.length;
  const refresh = ()=>page.evaluate(()=>window.dispatchEvent(new Event('unirank:refresh')));
  const checkLink = async (selector,url)=>{
    await page.focus(selector);
    await page.$eval(selector,a=>a.addEventListener('click',event=>{
      event.preventDefault();
      a.dataset.visited=a.href;
    },{once:true}));
    await page.keyboard.press('Enter');
    assert.deepEqual(await page.$eval(selector,a=>[a.dataset.visited,a.target,a.rel]),[url,'_blank','noopener noreferrer']);
  };
  media.mode='ready';
  for (const qid of new Set(approved.map(a=>a.qid))) {
    const owners=approved.filter(a=>a.qid===qid);
    const [account]=owners;
    const [countryCode,zh,en,ja]=schools[qid] ?? [null,account.name,account.name,account.name];
    const names={zh,en,ja};
    const local=Object.fromEntries(Object.entries(names).map(([lang,name])=>[lang,{...profiles[lang],name,website:null}]));
    directory.set('universities/'+qid,{release,profiles:local,university:{...university,id:qid,countryCode,names}});
    media.school={qid,accounts:owners,items:qid==='Q39913'?[article,feature].filter(Boolean):[],selection:qid==='Q39913'?selection:null};
    for (const [lang,heading,read,date] of [['zh','校方文章','查看校方原文','2024年3月6日'],
      ['en','University article','Read original post','Mar 6, 2024'],['ja','大学公式記事','公式記事を読む','2024/03/06']]) {
      for (const width of [1320,390]) {
        if (!schools[qid] && (lang!=='en' || width!==390)) continue;
        const mobile=width===390;
        await page.emulateTimezone(mobile?'Pacific/Kiritimati':'America/Los_Angeles');
        await page.setViewport({width,height:900,isMobile:mobile,hasTouch:mobile});
        const ready=page.waitForResponse(r=>r.url().endsWith('/'+qid+'/videos'));
        await go('/'+lang+'/university/'+qid+'/');
        await ready;
        await page.waitForSelector('[data-social] button');
        assert.equal(await page.$$eval('[data-social] button',els=>els.length),owners.length);
        for (const [i,a] of owners.entries()) {
          const tag='[data-social] > div:nth-child('+(i+1)+') button';
          assert.equal(await page.$eval(tag,el=>el.textContent),{youtube:'YouTube',instagram:'Instagram',x:'X'}[a.platform]);
          if (mobile) await page.tap(tag);
          else {await page.focus(tag);await page.keyboard.press('Enter');}
          await page.waitForSelector(tag+' + a');
          await checkLink(tag+' + a',a.url);
        }
        const shot = async (target,suffix)=>{
          if (!out) return;
          const el=await page.waitForSelector(target);
          await el.evaluate(e=>e.scrollIntoView({behavior:'instant',block:'center'}));
          await el.screenshot({path:join(out,[qid,lang,width,suffix].join('-')+'.png')});
        };
        await shot('.school-cover','tag');
        if (qid==='Q39913') {
          await page.waitForSelector(selector);
          assert.equal(await page.$eval(selector+' h2',el=>el.textContent),heading);
          assert.deepEqual(await page.$eval(selector+' time',el=>[el.dateTime,el.textContent]),['2024-03-06',date]);
          const text=await page.$eval(selector,el=>el.innerText);
          assert(text.includes(read) && text.includes(article.title));
          assert.equal(await page.$(selector+' :is(img,iframe,button,video)'),null);
          await checkLink(selector+' a',article.url);
          if (selection) {
            const picks=selector+' details';
            const summary=picks+' summary';
            await page.waitForSelector(summary);
            assert.equal(await page.$$eval(selector+' article',els=>els.length),2);
            assert.equal(await page.$eval(summary,el=>el.textContent),{zh:'校方推荐 4 期',en:'4 university picks',ja:'大学推薦の4本'}[lang]);
            assert.equal(await page.$eval(selector+' article:last-child time',el=>el.dateTime),'2022-11-07');
            await checkLink(selector+' article:last-child > a',feature.url);
            await page.$eval(summary,el=>el.scrollIntoView({block:'center',behavior:'instant'}));
            if (mobile) await page.tap(summary);
            else {
              await page.focus(summary);
              await page.keyboard.press('Enter');
            }
            await page.waitForSelector(picks+'[open]');
            assert.deepEqual(await page.$$eval(picks+' li a',els=>els.map(el=>[el.textContent,el.href])),
              selection.episodes.map(v=>[v.title,v.url]));
            assert.equal(await page.$(picks+' :is(time,button,iframe,img,video)'),null);
            await shot(selector,'selection');
            for (let i=1;i<=4;i++) await checkLink(picks+' li:nth-child('+i+') a',selection.episodes[i-1].url);
            await page.keyboard.press('Escape');
            assert(await page.$eval(summary,el=>el===document.activeElement && !el.parentElement.open));
          }
          await shot(selector,'article');
        } else assert.equal(await page.$(selector),null);
        assert.equal(await page.$('#videos'),null);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
    }
    console.log('Account and article layout passed',qid,owners.map(a=>a.platform).join(','));
    if (qid!=='Q39913') continue;
    const school=media.school;
    if (selection) {
      for (const mode of ['selection-offline','withdrawn-episode','wrong-url']) {
        media.mode=mode;
        school.selection=structuredClone(selection);
        if (mode==='withdrawn-episode') school.selection.episodes[1].withdrawn=true;
        if (mode==='wrong-url') school.selection.episodes[0].url+='&redirect=other';
        await refresh();
        await page.waitForSelector(selector+' summary',{hidden:true});
        assert.equal(await page.$$eval(selector+' article',items=>items.length),2);
        media.mode='ready';
        school.selection=selection;
        await refresh();
        await page.waitForSelector(selector+' summary');
      }
    }
    for (const mode of ['withdrawn','offline','malicious','empty']) {
      media.mode=mode;
      school.accounts=mode==='withdrawn'?[]:[account];
      school.items=mode==='empty'?[]:[mode==='malicious'?{...article,url:article.url+'&next=evil'}:article];
      await refresh();
      await page.waitForSelector(selector,{hidden:true});
      assert(await page.$('h1'));
      media.mode='ready';
      school.accounts=[account];
      school.items=[{...article,title:'長'.repeat(300)+'A'.repeat(400)}];
      await refresh();
      await page.waitForSelector(selector);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
    }
    const latest = Array.from({length:4},(_,n)=>{
      const id=String(n).repeat(11);
      return {...sample,id,account_id:account.account_id,url:'https://www.youtube.com/watch?v='+id,published_at:'2026-12-2'+n+'T00:00:00Z'};
    });
    school.items=[article,...latest];
    await refresh();
    await page.waitForSelector('#videos li:nth-child(4)');
    assert(await page.$(selector));
    const atom={...article,source_kind:'youtube_atom',url:'https://www.youtube.com/watch?v='+article.id,published_at:'2024-03-07T04:00:00Z'};
    school.items=[article,...latest,atom];
    await refresh();
    await page.waitForSelector(selector,{hidden:true});
    assert.equal(await page.$$eval('#videos li',els=>els.length),4);
    school.items=[article,atom];
    await refresh();
    await page.waitForSelector('#videos li a');
    assert.equal(await page.$('#videos button, #videos iframe, #university-articles'),null);
    await checkLink('#videos li a',atom.url);
    assert.equal(media.players.length,count);
  }
  await page.emulateTimezone('UTC');
  media.school=null;
  media.mode='off';
}
