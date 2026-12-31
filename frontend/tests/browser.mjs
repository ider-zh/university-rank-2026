import assert from 'node:assert/strict';
import { preview } from 'vite';
import puppeteer from 'puppeteer-core';
import { mediaFixture, checkMedia, checkArticles } from './media-browser.mjs';
import { checkAlumni } from './alumni-browser.mjs';
import { columns, encodeRow } from '../contracts/gaokao.mjs';

// Intercept the browser's API requests only in this test. Exercise the same
// compiled pages that ship, without adding fixtures or a switch to the app.
const executablePath = process.env.CHROME_BIN;
assert(executablePath, 'Set CHROME_BIN to a Chromium executable');
const version = 'a'.repeat(64);
const release = 'catalog-test', sample = 'sample-test';
const base = '/api/v1/site/' + version;
const hash = 'b'.repeat(64);
const id = 'Q1';
const school = {school_id:7,title:'示例学校',qid:id};
const credit = {author:'A. Example',title:'Library',source:'https://example.org/library',
  license:'CC0',licenseUrl:'https://creativecommons.org/publicdomain/zero/1.0/'};
const newsImage = {path:'/news/observatory.png',source:'https://commons.wikimedia.org/wiki/File:Observatory.png',
  credit:'Example Observatory',license:'Public domain'};
const site = {version,release,sample,universityCount:1,excludedCount:0,coverId:id,subjects:[
  {id:'art',name:'Art',count:1,url:base+'/subjects/art'}],years:[2026,2025],alumniIds:[id],
  nearby:[{id,hash,author:{en:'Library Credit',zh:'图书馆署名',ja:'図書館の撮影者'},source:credit.source}],display:{},streamBase:'https://example.org/photos'};
const names = {zh:'示例学校',en:'Example',ja:'テスト大学'};
const university = {id,names,countryCode:'CN',continent:'Asia',sourceRank:1,siteRank:1,sourceScore:0.79,
  metrics:{academic:0.79,faculty:0.79,financial:0.79,alumnus:0.79,reputation:0.79}};
const profiles = Object.fromEntries(Object.entries(names).map(([locale,name]) => [locale,{
  name,description:'Original text',descriptionLanguage:'en',website:'https://example.org/',wikiUrl:null,infobox:[],externalRankings:[],
}]));
const live = {qid:id,release,schemaVersion:'school-profile-v1',locales:{
  en:{descriptionMd:'Live English text.',infobox:[{key:'name',label:'Name',valueMd:names.en}]},
  zh:{descriptionMd:'动态简介。',infobox:[{key:'name',label:'名称',valueMd:names.zh}]},
}};
const photo = {hash,width:1200,height:600,caption:['图书馆','Library','図書館'],credits:[credit],
  parts:null,total:null,low:false,small:false,url:base+'/media/'+release+'/campus/'+id+'/'+hash+'.webp'};
const logo = {url:base+'/media/logo.webp',width:100,height:100};
const strings = new Map();
const row = encodeRow({school_id:7,subject_category:'综合',batch_name:'本科',score_min:623,
  score_min_status:'numeric',rank_min_status:'zero',rank_min:0,source_line:1},columns.institutions,strings);
const shard = {id:11,schools:{7:school.title},strings:[...strings.keys()],institutions:[row],majors:[]};
const catalog = {year:2026,provinces:[{id:11,name:'北京',files:[{file:'11.json',schoolIds:['7']}]}]};
const directory = new Map(Object.entries({
  rankings:{release,universities:[university],logos:{Q1:logo.url},featured:[{id,logo}]},
  'subjects/art':{release,source:'legacy-2025',rows:[{id,rank:2,score:0.79}]},
  'universities/Q1':{release,profiles,university},
  'universities/Q1/media':{id,release,logo,hero:null},
  'universities/Q1/campus':{schemaVersion:1,id,release,photos:[photo]},
  'universities/Q1/alumni':{release:sample,universityId:id,sprite:null,people:[
    {id:'Q2',names:{en:'Example Person'},relationshipVerified:false,descriptionLanguage:'en',description:'Hidden sentence.'}]},
  'universities/Q1/us':{id,release,institutions:[{name:'Example',outcomes:{
    median6:{value:0,unit:'USD',reportingYear:2023},debt:{value:null,unit:'USD'}},
    safety:[{year:2024,campusId:'1',campusName:'Main',category:'Criminal_Offenses',geography:'campus',
      metrics:[{key:'Arson',value:0},{key:'Robbery',value:null}]}]}]},
  'admissions/links':[school], 'admissions/schools':shard.schools, 'admissions/campus-codes':[],
  'gaokao/2025/school-provinces.json':{year:2025,schools:{}},
  'gaokao/2026/school-provinces.json':{year:2026,schools:{7:[11]}},
  'gaokao/2026/index.json':catalog, 'gaokao/2026/11.json':shard,
  credits:{names:{Q1:names},articles:{},media:{release,universities:{Q1:{logo,hero:null}}},campusIds:[id],news:[newsImage]},
}));
const server = await preview({preview:{host:'127.0.0.1',port:0}});
const origin = 'http://127.0.0.1:'+server.httpServer.address().port;
let browser;
try {
  browser = await puppeteer.launch({executablePath,headless:true,args:['--disable-background-networking']});
  const page = await browser.newPage();
  const calls = [], errors = [];
  const media = mediaFixture(origin);
  page.on('pageerror',err=>errors.push(err.message));
  await page.setRequestInterception(true);
  let brokenStage = 0;
  const broken = 'c'.repeat(64);
  let withdrawn = false, badSchool = false, removeProfile = false;
  page.on('request',request=>{
    const url = new URL(request.url());
    if (media.handle(request,url)) return;
    const path = url.pathname;
    if (!path.startsWith('/api/')) {
      if (url.origin !== origin || /^\/(media|news|data|content|school-profiles|us-data|overviews)\//.test(path)) {
        errors.push(path);
        return request.abort();
      }
      return request.continue();
    }
    calls.push(path);
    const headers = {'access-control-allow-origin':origin,'cache-control':'no-store'};
    if (path.startsWith(base+'/media/') || path===base+newsImage.path) return request.respond({headers,contentType:'image/png',
      body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=','base64')});
    if (brokenStage === 1 && path === base+'/universities/Q1/content') {
      brokenStage++;
      return request.respond({status:409,headers});
    }
    if (brokenStage >= 2 && path === '/api/v1/site') return request.respond({status:200,headers,
      contentType:'application/json',body:JSON.stringify({...site,subjects:[],version:broken})});
    if (path === '/api/v1/site/'+broken+'/universities/Q1') {
      const status = brokenStage === 2 ? 503 : 409;
      brokenStage = status === 503 ? 3 : 0;
      return request.respond({status,headers});
    }
    const data = path==='/api/v1/site' ? site
      : path==='/api/v1/universities/Q1/profile' ? (removeProfile ? null : badSchool ? {...live,qid:'Q2'} : live)
      : path==='/api/v1/schools/Q1/news' ? {schemaVersion:1,entityId:id,updatedAt:'2020-01-01T00:00:00Z',
        items:[{title:'News headline',image:newsImage,source:'Example',sourceType:'official',language:'en',
          publishedAt:'2020-01-01T00:00:00Z',url:'https://example.org/news'}]}
      : path.startsWith(base+'/') && !withdrawn ? directory.get(path.slice(base.length+1)) : null;
    return request.respond({status:data?200:404,headers,contentType:'application/json',body:JSON.stringify(data??{})});
  });
  const go = path => page.goto(origin+path);
  const has = text => page.waitForFunction(text=>document.body.innerText.includes(text),{timeout:15000},text);
  const body = () => page.evaluate(()=>document.body.innerText);
  await go('/en/?subject=art');
  await has('0.79');
  assert.equal(await page.$eval('tbody img',img=>new URL(img.src).pathname),logo.url);
  await go('/ja/university/Q1/');
  await has('Live English text.');
  assert.equal(await page.$eval('[data-school-profile] p',p=>p.closest('[lang]').lang),'en');
  await has('News headline');
  await page.waitForSelector('#gallery img');
  await has('図書館の撮影者');
  await page.waitForSelector('#news img');
  assert.equal(await page.$('[data-alumni]'),null);
  assert.equal(await page.$eval('#news img',img=>new URL(img.src).pathname),base+newsImage.path);
  assert(!calls.some(p=>p.includes('/admissions/')||p.includes('/gaokao/')));
  await checkMedia(page,go,media);
  await checkArticles(page,go,media,directory,university,profiles,release);
  const campusEntry = directory.get('universities/Q1/campus');
  const secondHash = 'e'.repeat(64);
  const photo2 = {...photo,hash:secondHash,url:base+'/media/'+release+'/campus/'+id+'/'+secondHash+'.webp',caption:['体育馆','Gym','体育館']};
  directory.set('universities/Q1/campus',{...campusEntry,photos:[photo,photo2]});
  await page.emulateMediaFeatures([{name:'prefers-reduced-motion',value:'reduce'}]);
  await go('/ja/university/Q1/');
  await page.waitForSelector('#gallery [data-progress]');
  await page.$eval('#gallery',el=>el.scrollIntoView({behavior:'instant',block:'center'}));
  await page.waitForFunction(()=>document.querySelector('#gallery').innerText.includes('1 / 2'),{timeout:15000});
  const slideButtonText = () => page.$eval('#gallery button',b=>b.textContent);
  assert((await slideButtonText()).includes('スライドショーを一時停止'));
  await page.waitForFunction(()=>document.querySelector('#gallery').innerText.includes('2 / 2'),{timeout:15000});
  await page.$eval('#gallery button',b=>b.click());
  assert((await slideButtonText()).includes('スライドショーを再生'));
  await page.emulateMediaFeatures([]);
  directory.set('universities/Q1/campus',campusEntry);
  await page.setViewport({width:800,height:600});
  await go('/ja/image-credits/#Q1');
  await has('A. Example');
  await has(newsImage.credit);
  assert.equal(await page.$eval('a[href*="Observatory.png"]',a=>a.href),newsImage.source);
  await go('/zh/gaokao/school/?school=7&province=11&year=2026');
  await has('623');
  await has('动态简介。');
  assert(page.url().includes('/zh/university/Q1/?year=2026&province=11#gaokao'));
  university.countryCode = 'US';
  await go('/en/university/?id=Q1');
  await has('Live English text.');
  await page.$eval('section[aria-label="US campus safety & student outcomes"]',section=>section.scrollIntoView({behavior:'instant'}));
  await page.waitForSelector('[data-campus-safety]');
  await page.focus('[data-campus-safety] summary');
  await page.keyboard.press('Enter');
  await has('Undisclosed');
  assert.deepEqual(await page.$$eval('[data-campus-safety] dd',nodes=>nodes.map(n=>n.textContent)),['0','Undisclosed']);
  assert(!(await body()).includes('Hidden sentence.'));
  // The snapshot may still carry older text when a live record is withdrawn.
  directory.set('universities/Q1/profile', {...live,locales:{...live.locales,
    en:{...live.locales.en,descriptionMd:'Older approved text.'}}});
  await page.reload();
  await has('Live English text.');
  removeProfile=true;
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  await has('Original text');
  assert(!(await body()).includes('Live English text.'));
  assert(!(await body()).includes('Older approved text.'));
  directory.delete('universities/Q1/profile');
  removeProfile=false;
  badSchool=true;
  await go('/en/university/Q1');
  await has('Original text');
  assert(!(await body()).includes('Live English text.'));
  site.alumniIds=[];
  site.coverId=null;
  directory.get('rankings').featured=[{id,logo:null}];
  for (const name of ['alumni','campus','media','us']) directory.delete('universities/Q1/'+name);
  badSchool=false;
  await go('/zh/');
  await page.waitForSelector('tbody a[href="/zh/university/Q1/"]');
  await page.click('tbody a[href="/zh/university/Q1/"]');
  await has('动态简介。');
  await has('News headline');
  assert.equal(await page.$('[data-alumni],#gallery,[role=alert]'),null);
  await go('/en/university/Q1/');
  await has('Live English text.');
  brokenStage=1;
  const before = calls.filter(p=>p==='/api/v1/site').length;
  await page.reload();
  await has('Try again');
  await page.click('[role=alert] button');
  await has('Live English text.');
  assert.equal(calls.filter(p=>p==='/api/v1/site').length-before,3);
  withdrawn=true;
  await page.reload();
  await has('Choose a university');
  assert.equal(await page.$('h1'),null);
  assert.deepEqual(errors,[]);
  await checkAlumni(browser,origin,{site,university,profiles});
  console.log('Passed subject units, logos, live-only profile, fallback language, gallery, attribution, alumni, news, admissions, zero and missing safety reports, invalid profile and withdrawal');
} finally {
  await browser?.close();
  await server.close();
}
