import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,readdirSync} from 'node:fs';
import { SITE_LOCALES, siteCopy } from '../src/lib/locale-routing.mjs';
import { localizedText, messages, score, ui } from '../src/lib/i18n.mjs';
import { labels } from '../src/lib/gaokao-copy.ts';
import { profileCopy } from '../src/lib/school-profile.mjs';
import { nearbyCredit, coverCredit } from '../src/lib/nearby-credits.mjs';
import { schoolRoute, statusRoute } from '../src/lib/dev-api.mjs';

for (const locale of SITE_LOCALES) {
  test(locale + ' dictionary has matching keys and interpolation variables', () => {
    for (const table of [siteCopy,profileCopy]) {
      assert.deepEqual(Object.keys(table[locale]).sort(),Object.keys(table.en).sort());
    }
    assert.deepEqual(Object.keys(labels(locale)),Object.keys(labels('en')));
    for (const [key,entries] of Object.entries(messages)) {
      assert.equal(entries.length, SITE_LOCALES.length, key);
      const args = text => [...text.matchAll(/\{(\w+)\}/g)].map(m=>m[1]).sort();
      assert.ok(ui(locale,key).trim(),key);
      assert.deepEqual(args(entries[SITE_LOCALES.indexOf(locale)]),args(entries[0]),key);
    }
    assert.ok(ui(locale,'results',{count:0}).includes('0'));
  });

  test(locale + ' reports an actual language for missing names and preserves zero and fractional point scores', () => {
    assert.deepEqual(localizedText({en:'Example'},locale), {lang:'en',text:'Example'});
    assert.equal(localizedText({},locale), null);
    assert.equal(score(0,locale),'0.00');
    assert.equal(score(0.79,locale),'0.79');
    assert.equal(score(78.9,locale),'78.90');
  });

  test(locale + ' old paths map internally and keep raw query parameters', () => {
    const root = '/' + locale + '/university/';
    for (const suffix of ['Q1','Q1/','Q1/?year=2026&q=%23','?id=Q1','?school=1','Q0/','abc/']) {
      const request = {url:root+suffix};
      let calls = 0;
      schoolRoute(request,{},()=>calls++);
      assert.equal(calls,1);
      assert.equal(request.url,root+suffix.replace(/^Q1\/?/,''));
    }
  });
}

test('API credits require exact school, digest, language and cover license', () => {
  const id = 'Q1', hash = 'a'.repeat(64);
  assert.equal(nearbyCredit([{id,hash,author:{},source:'https://example.org'}],id,hash,'ja'),null);
  assert.equal(nearbyCredit([{id,hash,author:'Name',source:'javascript:alert(1)'}],id,hash,'en'),null);
  const row = {id, hash, cover:true, author:'Example', source:'https://example.org/art',license:'CC0', licenseUrl:'https://example.org/license'};
  const items = [row];
  assert.equal(nearbyCredit(items,'Q2',hash,'ja'),null);
  assert.equal(nearbyCredit(items,id,hash.slice(0,16),'zh'),null);
  for (const locale of SITE_LOCALES) assert.deepEqual(nearbyCredit(items,id,hash,locale),row);
  const photo = {sha256:hash,sourcePage:row.source,license:row.license,licenseUrl:row.licenseUrl,
    url:'https://example.org/heros/Q1.'+hash.slice(0,16)+'.webp'};
  assert.deepEqual(coverCredit(items,id,photo),row);
  for(const key of Object.keys(photo)) assert.equal(coverCredit(items,id,{...photo,[key]:photo[key].slice(0,-1)}),null);
});

test('the production entry points cannot read a local university release', () => {
  const files = readdirSync('src',{recursive:true}).filter(name=>/\.(astro|tsx?|mjs|json)$/.test(name));
  for (const file of files) {
    const source = readFileSync('src/'+file,'utf8');
    assert.doesNotMatch(file,/\.json$/,file);
    assert.doesNotMatch(source,/UNIRANK_(?:SAMPLE|STATIC|ASSET|ISOLATED)|\/data\/gaokao|\/school-profiles\/|\/us-data\/|catalog-\d{8}T|sample-\d{8}T/,file);
  }
  assert.equal(JSON.parse(readFileSync('package.json')).scripts.build,'astro build');
});

test('preview and development keep the status shell read-only and private', () => {
  for (const path of ['/system/status','/system/status.html']) {
    const headers = {};
    const req = {url:path,method:'GET'};
    statusRoute(req,{setHeader:(key,value)=>{headers[key]=value;}},()=>{});
    assert.equal(req.url,'/system/status.html');
    assert.equal(headers['Cache-Control'],'no-store');
    assert.equal(headers['X-Robots-Tag'],'noindex, nofollow');
    let status;
    statusRoute({url:path,method:'POST'},{writeHead(code){status=code;return {end(){}};}},assert.fail);
    assert.equal(status,405);
  }
});
