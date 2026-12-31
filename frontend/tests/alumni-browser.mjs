import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { ui } from '../src/lib/i18n.mjs';
import { join } from 'node:path';

const people = Array.from({length:17},(_,i) => ({
  id:'Q'+(i+10), names:i === 15 ? {en:'Person 16'} : {zh:'示例校友 '+(i+1),en:'Person '+(i+1),ja:'出身者'+(i+1)},
  descriptions:i === 15 ? {
    zh:'研究海洋温度变化对珊瑚礁生态系统影响的生物学家',
    en:'Marine biologist studying how rising ocean temperatures affect coral reef ecosystems and coastal biodiversity',
    ja:'海水温の変化がサンゴ礁の生態系や沿岸の生物多様性に与える影響を調べる海洋生物学者',
  } : {zh:'研究海洋生态与珊瑚保护的生物学家',en:'Marine biologist studying coral conservation',ja:'サンゴの保全を研究する海洋生物学者'},
  relationshipVerified:true,creditId:createHash('sha256').update('credit-'+i).digest('hex'),
  rect:{x:i%4*120,y:Math.floor(i/4)*150,width:120,height:150},
}));
const credits = people.map(({id:personId,names,creditId}) => ({
  universityId:'Q1',personId,names,creditId,title:'Portrait',author:'Example artist',
  license:'CC0',sourceUrl:'https://commons.wikimedia.org/wiki/File:Example-'+personId+'.webp',
  licenseUrl:'https://creativecommons.org/publicdomain/zero/1.0/',modifications:ui('en','alumniEdits'),
}));

export async function checkAlumni(browser,origin,{site,university,profiles}) {
  const page = await browser.newPage();
  const errors = [], calls = [];
  page.on('pageerror',error => errors.push(error.message));
  const school = {...university,countryCode:'CA'};
  const {release} = site;
  let version = site.version, count, sprite, roster, imageStatus, imageBody;
  const base = () => '/api/v1/site/'+version;
  async function setup(size) {
    count = size;
    const height = 150*Math.ceil(count/4);
    imageStatus = 200;
    imageBody = Buffer.from(await page.evaluate(height => {
      const canvas = document.createElement('canvas');
      canvas.width = 480;
      canvas.height = height;
      const ctx = canvas.getContext('2d');
      for (let i=0;i<16;i++) {
        ctx.fillStyle = 'hsl('+((205+37*i)%360)+' 32% 66%)';
        ctx.fillRect(i%4*120,Math.floor(i/4)*150,120,150);
        ctx.fillStyle = '#192c3c';
        ctx.font = '26px Georgia';
        ctx.fillText(String(i+1).padStart(2,'0'),i%4*120+47,Math.floor(i/4)*150+80);
      }
      return canvas.toDataURL('image/webp').split(',')[1] || '';
    },height),'base64');
    const hash = createHash('sha256').update(imageBody).digest('hex');
    sprite = {url:base()+'/media/alumni/Q1/'+hash+'.webp',width:480,height};
    roster = {release,universityId:'Q1',sprite,people:structuredClone(people.slice(0,count))};
    calls.length = 0;
  }
  await page.setRequestInterception(true);
  page.on('request',request => {
    const url = new URL(request.url());
    const path = url.pathname;
    if (url.protocol === 'data:') return request.continue();
    if (!path.startsWith('/api/')) return url.origin === origin ? request.continue() : request.abort();
    calls.push(path);
    const headers = {'access-control-allow-origin':origin,'cache-control':'private, no-store'};
    if (path === sprite.url) {
      if (imageStatus === 409) {
        version = 'c'.repeat(64);
        sprite.url = base()+'/media/alumni/Q1/'+sprite.url.split('/').pop();
        imageStatus = 200;
        return request.respond({status:409,headers});
      }
      return request.respond({status:imageStatus,headers,contentType:'image/webp',body:imageBody});
    }
    const route = path.slice(base().length);
    const data = path === '/api/v1/site' ? {...site,version,subjects:[],alumniIds:count?['Q1']:[]} :
      route === '/credits' ? {media:{universities:{},release},news:[],articles:{},campusIds:[],
        names:{Q1:school.names},alumni:credits.slice(0,count)} :
      route === '/universities/Q1/alumni' ? roster :
      /^\/universities\/Q[12]$/.test(route) ? {release,profiles,university:{...school,id:route.split('/').pop()}} : null;
    return request.respond({status:data?200:404,headers,contentType:'application/json',body:JSON.stringify(data)});
  });
  const grid = '[data-alumni]';
  const portrait = grid+' .portrait';
  const photo = portrait+' img';
  const toggle = '[aria-controls="alumni-grid"]';
  const go = async (locale='en') => {
    await page.goto(origin+'/'+locale+'/university/Q1/');
    await page.waitForSelector('h1');
  };
  const open = async () => {
    const tip = await page.waitForSelector('.alumni-bio:not([hidden])',{visible:true});
    assert(await tip.evaluate(el => {
      const box = el.getBoundingClientRect();
      return box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight &&
        box.bottom <= el.closest('article').querySelector('a').getBoundingClientRect().top;
    }));
  };
  const closed = () => page.waitForSelector('.alumni-bio:not([hidden])',{hidden:true});
  const visible = () => page.$$eval('.alumni-card',cards => cards.filter(c => c.offsetHeight).length);
  const reads = () => calls.filter(path => path.includes('/media/alumni/')).length;
  const refresh = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  const capture = async name => {
    const directory = process.env.ALUMNI_SCREENSHOTS;
    if (directory) await page.screenshot({path:join(directory,name+'.png')});
  };
  await page.setViewport({width:1280,height:900});
  for (const locale of ['zh','en','ja']) {
    await setup(16);
    await go(locale);
    await page.waitForSelector(photo);
    assert.equal(await visible(),16);
    assert.equal(reads(),1);
    assert.deepEqual(await page.$$eval('.alumni-card',cards => cards.map(card => {
      const img = card.querySelector('img'), a = card.querySelector('a');
      const crop = img.parentElement.getBoundingClientRect(), rect = img.getBoundingClientRect();
      return [a.href,a.textContent,a.lang,img.alt,crop.x-rect.x,crop.y-rect.y,crop.width,crop.height];
    })),people.slice(0,16).map(p => ['https://www.wikidata.org/wiki/'+p.id,p.names[locale] || p.names.en,
      p.names[locale] ? locale : 'en',p.descriptions[locale],p.rect.x,p.rect.y,120,150]));
    await page.$eval(grid,el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await page.hover(portrait);
    await open();
    if (locale === 'zh') await capture('desktop-hover');
    assert.equal(await page.$eval('.alumni-bio:not([hidden])',el => el.textContent),people[0].descriptions[locale]);
    await page.mouse.move(0,0);
    await closed();
    await page.focus(grid+' summary');
    await page.keyboard.press('Tab');
    await open();
    const ax = await page.accessibility.snapshot({root:await page.$(portrait)});
    assert.equal(ax.name,people[0].names[locale]);
    assert.equal(ax.description,people[0].descriptions[locale]);
    await page.keyboard.press('Escape');
    await closed();
    await page.keyboard.press('Enter');
    await open();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement.href),'https://www.wikidata.org/wiki/Q10');
    await page.keyboard.press('Escape');
    await page.click(portrait);
    await page.mouse.move(0,0);
    await open();
    if (locale !== 'zh') {
      await page.$eval(grid,el => el.style.zoom = 2);
      await page.hover('.alumni-card:last-child button');
      await open();
      const last = await page.$eval('.alumni-card:last-child .alumni-bio',el => {
        const box = el.getBoundingClientRect();
        return [el.textContent,box.top >= el.parentElement.getBoundingClientRect().top,el.scrollWidth <= el.clientWidth];
      });
      assert.deepEqual(last,[people[15].descriptions[locale],true,true]);
      await page.$eval(grid,el => el.style.zoom = 1);
    }
    assert.equal(await page.$(grid+' a[href*="image-credits"]'),null);
    await page.goto(origin+'/'+locale+'/image-credits/#alumni-Q1');
    await page.waitForSelector('#alumni-Q1 li');
    assert.equal(new URL(page.url()).pathname,'/'+locale+'/image-credits/');
    assert.equal(await page.$$eval('#alumni-Q1 li',rows => rows.length),16);
    assert.equal(await page.$eval('#alumni-Q1 li p',el => el.textContent),ui(locale,'alumniEdits'));
    assert.deepEqual(await page.$$eval('#alumni-Q1 li:first-child a',links => links.map(a=>a.href)),
      [credits[0].sourceUrl,credits[0].licenseUrl]);
    assert.equal(reads(),1);
  }
  await setup(5);
  await go('zh');
  await page.waitForSelector(photo);
  for (const next of ['en','ja']) {
    await page.click('[data-language-trigger]');
    await Promise.all([page.waitForNavigation(),page.click('[data-locale-switch="'+next+'"]')]);
    await page.waitForSelector(photo);
    assert.equal(await page.$eval(photo,img=>img.alt),people[0].descriptions[next]);
    assert.equal(await page.evaluate(() => sessionStorage.getItem('unirank:alumni-locale')),null);
    assert.equal(reads(),1);
  }
  await setup(5);
  imageStatus = 409;
  await go();
  await page.waitForSelector(photo);
  assert.equal(reads(),2);
  assert.equal(calls.filter(path => path === '/api/v1/site').length,2);
  assert.equal(await page.$(grid+' a[href*="image-credits"]'),null);
  await page.goto(origin+'/zh/image-credits/#alumni-Q1');
  await page.waitForSelector('#alumni-Q1 li');
  await setup(0);
  version = 'd'.repeat(64);
  await refresh();
  await page.waitForSelector('#alumni-Q1',{hidden:true});
  await page.setViewport({width:375,height:812,isMobile:true,hasTouch:true});
  for (const locale of ['zh','en','ja']) {
    await setup(0);
    await go(locale);
    await page.waitForSelector('[data-alumni-pending]');
    assert.equal(await page.$eval('[data-alumni-pending] p',el=>el.textContent),ui(locale,'alumniPending'));
    assert.equal(calls.some(p => p.endsWith('/alumni')),false);
    await setup(1);
    const {id,names,relationshipVerified} = people[0];
    roster = {release,universityId:'Q1',sprite:null,people:[{id,names,relationshipVerified}]};
    await go(locale);
    await page.waitForSelector(grid+' li');
    assert.equal(await page.$eval(grid+' li',el=>el.textContent),names[locale]);
    assert.equal(await page.$(grid+' :is(img,button,a[href*="image-credits"]),[data-alumni-pending]'),null);
    assert.equal(reads(),0);
  }
  for (const size of [0,1,4,5,15,16]) {
    await setup(size);
    await go('zh');
    if (size) await page.waitForSelector(photo);
    assert.equal(await visible(),Math.min(size,4));
    assert.equal(reads(),size ? 1 : 0);
    if (size <= 4) {
      assert.equal(await page.$(toggle),null);
      if (!size) assert.equal(calls.some(p => p.endsWith('/alumni')),false);
      continue;
    }
    assert.equal(await page.$eval(toggle,el=>el.textContent),ui('zh','alumniAll',{count:size}));
    await page.$eval(grid,el=>el.scrollIntoView({block:'start',behavior:'instant'}));
    await page.tap(portrait);
    await open();
    assert.equal(new URL(page.url()).pathname,'/zh/university/Q1/');
    if (size === 16) await capture('mobile-tap');
    await page.tap(portrait);
    await closed();
    await page.tap(toggle);
    assert.equal(await visible(),size);
    await page.tap(portrait);
    await open();
    await page.tap(portrait);
    await closed();
    await page.tap(portrait);
    await open();
    await page.touchscreen.tap(5,150);
    await closed();
    await page.tap(toggle);
    assert.equal(await visible(),4);
    assert.equal(reads(),1);
  }
  await setup(5);
  imageBody = Buffer.from('invalid webp');
  await go();
  await page.waitForNetworkIdle();
  assert.equal(await page.$(photo),null);
  await page.tap(portrait);
  await open();
  assert.equal(await page.$eval('.alumni-card a',a=>a.textContent),'Person 1');
  await setup(5);
  await page.tap('[data-alumni] + [role=alert] button');
  await page.waitForSelector(photo);
  await page.evaluate(() => {
    history.pushState({},'','/en/university/Q2/');
    dispatchEvent(new PopStateEvent('popstate'));
  });
  await page.waitForSelector(grid,{hidden:true});
  for (const invalidate of [
    r => r.sprite = null,
    r => r.people = people,
    r => r.people[0].relationshipVerified = false,
    r => r.people[0].descriptions.ja = '',
    r => r.people[1].id = r.people[0].id,
    r => r.people[0].rect.x = 120,
    r => r.sprite.url = r.sprite.url.replace('Q1','Q2'),
    r => r.release = 'old',
  ]) {
    await setup(5);
    invalidate(roster);
    await go();
    await page.waitForNetworkIdle();
    assert.equal(await page.$(grid),null);
    assert.equal(reads(),0);
  }
  await setup(16);
  imageStatus = 404;
  await go();
  await page.waitForNetworkIdle();
  assert.equal(await page.$(grid),null);
  await setup(16);
  await go();
  await page.waitForSelector(photo);
  await page.tap(portrait);
  await open();
  version = 'e'.repeat(64);
  await setup(1);
  await refresh();
  await page.waitForFunction(() => document.querySelectorAll('.portrait img').length === 1);
  await closed();
  assert.equal(reads(),1);
  version = 'f'.repeat(64);
  await setup(0);
  await refresh();
  await page.waitForSelector(grid,{hidden:true});
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('Passed alumni crops, translations, interaction, credits, rejection, switch and withdrawal');
}
