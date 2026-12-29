import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { extractDetails, listExcerpt } from '../backend/pipelines/news/details.mjs';
import { translateSummaries } from '../backend/pipelines/news/translate.mjs';
import { openStore } from '../backend/api/news/store.mjs';
import { model } from '../backend/agents/news/model.mjs';
import { parseFeed, parseList, supplements } from '../backend/pipelines/news/discovery/sources.mjs';

const item = { title:'New telescope', url:'https://example.org/news/story', source:'University News',
  language:'en', publishedAt:'2026-12-15T01:00:00Z', sourceType:'official' };
const doc = '<h1>New telescope</h1>';
const summary = 'The new instrument allows astronomers to study distant galaxies.';

test('verified article metadata, bylines and opt-in feed excerpts', () => {
  const html = doc + '<meta name="author" content="Marie Ward"><meta name="description" content="' +
    summary + '"><p class="news-author"><span class="mr-3">By Carol Smith, Faculty of Arts</span></p>';
  assert.deepEqual(extractDetails(html,item), {summary,author:'Carol Smith'});
  assert.equal(extractDetails(doc+'<meta property="og:author" content="Fran Bell | MIT News">',item).author,'Fran Bell');
  const ld = { '@type':'NewsArticle', author:{'@type':'Person', name:'Ana Silva'}, description:summary };
  assert.deepEqual(extractDetails(doc+'<script type="application/ld+json">'+JSON.stringify(ld)+'</script>',item),
    {summary,author:'Ana Silva'});
  const feed = '<rss><channel><item><description><![CDATA[<b>'+summary+'</b>]]></description></item></channel></rss>';
  assert.equal(parseFeed(feed)[0].summary,undefined);
  assert.equal(extractDetails(null,item,parseFeed(feed,{details:true})[0]).summary,summary);
});

test('skip mismatches, filler, publisher names, credits and research author lists', () => {
  for (const author of ['UCLA Newroom','University News','Photo: John Doe','U. Chicago','Staff Reporter']) {
    const html = doc + '<meta name="author" content="'+author+'"><meta name="description" content="New telescope">';
    assert.deepEqual(extractDetails(html,item), {summary:undefined,author:undefined});
  }
  for (const s of ['By Fred Ross, Research Institute of Engineering','Subscribe to our weekly newsletter for more news.',
    '8world Online, 16 December 2026']) assert.equal(extractDetails(null,item,{summary:s}).summary,undefined);
  const meta = '<meta name="description" content="'+summary+'">';
  assert.equal(extractDetails('<h1>Another page</h1>'+meta,item).summary,undefined);
  assert.equal(extractDetails(doc+'<link rel="canonical" href="https://example.org/elsewhere">'+meta,item).summary,undefined);
  assert.equal(extractDetails(doc+'<div class="paper-author">Prof Sam Hill</div>',item).author,undefined);
});

test('only translate stored excerpts, preserve names and stop serving stale data on title changes', async t => {
  const dir=mkdtempSync(join(tmpdir(),'news-details-'));
  const path=join(dir,'news.sqlite');
  const store=openStore(path,new Set(['Q13371']));
  const db=new DatabaseSync(path);
  t.after(()=>{ db.close();store.close();rmSync(dir,{recursive:true}); });
  store.ingest('Q13371',[item]);
  assert.equal(await translateSummaries(db,assert.fail),'idle');
  db.prepare('INSERT INTO news_details VALUES(?,?,?,?,?,0)').run('Q13371',item.url,item.title,summary,'Carol Smith');
  assert.equal(await translateSummaries(db,prompt=>{
    assert.ok(prompt.includes(summary));
    assert.doesNotMatch(prompt,/Carol Smith|example.org/);
    return {model,value:{items:[{zh:'这台新仪器可帮助天文学家研究遥远的星系。'}]}};
  }),'saved');
  const row=store.list('Q13371').items[0];
  assert.equal(row.summary,summary);
  assert.equal(row.author,'Carol Smith');
  assert.equal(row.summaryTranslations.zh.model,model);
  assert.equal(await translateSummaries(db,prompt=>{
    assert.match(prompt,/Japanese/);
    return {model,value:{items:[{ja:'新しい望遠鏡で遠方の銀河を観測できます。'}]}};
  }),'saved');
  assert.equal(store.list('Q13371').items[0].summaryTranslations.ja.model,model);
  assert.equal(await translateSummaries(db,assert.fail),'idle');
  store.ingest('Q13371',[{...item,title:'Another title'}]);
  assert.equal(store.list('Q13371').items[0].author,undefined);
  assert.equal(store.list('Q13371').items[0].summary,undefined);
});

test('long excerpts, independent target holds and stale in-flight summaries survive restart', async t=>{
  const dir=mkdtempSync(join(tmpdir(),'summary-retry-'));
  const path=join(dir,'db.sqlite');
  const id='Q13371';
  const store=openStore(path,new Set([id]));
  let db=new DatabaseSync(path);
  t.after(()=>{ db.close(); store.close(); rmSync(dir,{recursive:true}); });
  store.ingest(id,[{...item,language:'zh-Hans'}]);
  db.prepare('INSERT INTO news_details VALUES(?,?,?,?,?,0)').run(id,item.url,item.title,'望远镜用于观测遥远的星系。',null);
  const long='A large telescope can observe distant galaxies.\n'.repeat(25);
  assert.equal(await translateSummaries(db,()=>({model,value:{items:[{en:long}]}}),1),'saved');
  db.close();
  db=new DatabaseSync(path);
  const translated=store.list(id).items[0].summaryTranslations;
  assert.ok(translated.en.summary.length>1024);
  assert.doesNotMatch(translated.en.summary,/\n/);
  assert.equal(await translateSummaries(db,()=>{
    store.ingest(id,[{...item,title:'Updated headline'}]);
    return {model,value:{items:[{ja:'新しい望遠鏡で銀河を観測します。'}]}};
  },610000),'deferred');
  assert.equal(db.prepare('SELECT count(*) n FROM news_summaries').get().n,1);
  assert.equal(store.list(id).items[0].summaryTranslations,undefined);
});

test('a supplementary newsroom excerpt must match article, title and publication time', () => {
  const [profile] = supplements.get('Q13371');
  const rows = parseList(`<div class="hms_card" data-entity-display="search_result">
    <h2><a href="/news/new-telescope">${item.title}</a></h2>
    <div class="every_card__details"><time datetime="${item.publishedAt}"></time>
    <p class="field-teaser-text">${summary}</p></div></div>`, profile);
  const story = {...item, url:'https://hms.harvard.edu/news/new-telescope'};
  assert.equal(listExcerpt(rows,profile,story),summary);
  for (const change of [{title:'Updated'}, {publishedAt:'2026-12-16T01:00:00Z'}, {url:item.url}])
    assert.equal(listExcerpt(rows,profile,{...story,...change}),undefined);
});
