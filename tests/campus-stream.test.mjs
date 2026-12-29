import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mergeCampusUpdates as merge, validManifest} from '../contracts/campus.mjs';
const item={hash:'a'.repeat(64),caption:['A','B','C'],width:800,height:600,credits:[{source:'https://commons.wikimedia.org/wiki/File:A.jpg',author:'X',license:'CC BY 4.0',licenseUrl:'https://creativecommons.org/licenses/by/4.0',title:'File:A.jpg'}]};
const delta={id:'Q1',release:'r',photos:[item,item]};
test('incremental photos validate, deduplicate, and keep existing images',()=>{
 const m=merge(null,delta,'Q1','r');
 assert.ok(validManifest(m,'Q1','r'));
 assert.equal(m.photos.length,1);
 assert.equal(merge(m,delta,'Q1','r').photos.length,1);
 assert.equal(merge(m,{...delta,photos:[{...item,hash:'b'.repeat(64)}]},'Q1','r').photos.length,2);
});
test('wrong campus, unsafe credits, release drift and invalid bytes cannot supply a URL',()=>{
 for(const bad of [{id:'Q2'},{release:'s'},{photos:[{...item,hash:'../'}]},{photos:[{...item,credits:[{...item.credits[0],licenseUrl:'javascript:x'}]}]}])
 assert.equal(merge(null,{...delta,...bad},'Q1','r'),null);
});
