import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { runModel } from '../../../harness/client.mjs';
import { gateway } from './gateway.fixture.mjs';
import { discoverBatch, allowedModel, needsDiscovery, inspectCandidates, recheckCached } from './discover.mjs';
import { collectNews, identity } from './collect.mjs';
import { openState } from './state.mjs';
import { crawlRules, publicIP, safeURL } from './network.mjs';
import { verifiedItems } from './verified.mjs';
import { inventory, report } from './coverage.mjs';
import { readRelease, releases } from './sources.mjs';

const qid = 'Q49112';
const now = Date.parse('2026-12-18T01:00:00Z');
const day = 86400_000;
const home = 'https://yale.edu/';
const list = home + 'news/';
const feed = list + 'feed/';
const map = home + 'news-sitemap.xml';
const urls = [list + 'first-paper', list + 'second-paper'];
const titles = ['Research on fish', 'Research on plants'];
const published = '2026-12-15T12:00:00Z';
const model = 'newapi/qwen4-35b-a3b';
const picks = [{ id: 1, kind: 'feed' }];

function fixture() {
  const pages = new Map([
    [home, '<link type="application/rss+xml" href="/news/feed/" />'
      + '<a href="/news/">大学新闻</a><a href="//yale.edu.evil.org/news/">News</a>'
      + '<a href="/news/?token=secret">News</a><script>untrusted body</script>'],
    [home + 'robots.txt', 'Sitemap: ' + map],
    [feed, '<rss><channel>' + urls.map((url, i) => '<item><title>' + titles[i] + '</title><link>' + url
      + '</link><pubDate>' + published + '</pubDate></item>').join('') + '</channel></rss>'],
    [list, urls.map(url => '<a href="' + url + '">Link</a>').join('')],
    [map, '<urlset>' + urls.map(url => '<url><loc>' + url + '</loc><lastmod>2026-12-18</lastmod></url>').join('') + '</urlset>'],
    ...urls.map((url, i) => [url, '<html lang="en"><link rel="canonical" href="' + url + '">'
      + '<meta property="article:published_time" content="' + published + '">'
      + '<meta property="og:title" content="' + titles[i] + '"><h1>' + titles[i] + '</h1></html>']),
  ]);
  return { pages, load: async url => {
    if (!pages.has(url)) throw Error('Unexpected request');
    return pages.get(url);
  } };
}

test('local Qwen discovery persists evidence and collectNews revalidates after restart without a model', async t => {
  const dir = mkdtempSync(join(tmpdir(), 'news-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const dbPath = join(dir, 'test.sqlite');
  const { load, pages } = fixture();
  let calls = 0;
  const infer = async prompt => {
    calls++;
    assert.doesNotMatch(prompt, /secret|evil|untrusted body|https:/);
    assert.match(prompt, /大学新闻/);
    return { model, value: { picks } };
  };
  const result = await discoverBatch([qid, qid, 'Q999999999999', 'Q41506'], { dbPath, load, now, infer });
  assert.equal(result[0].status, 'active');
  assert.equal(calls, 1);
  const state = openState(dbPath);
  const data = state.read(qid);
  assert.equal(data.active.evidence.length, 2);
  assert.equal(data.active.model, model);
  assert.equal(data.lastSuccess, now);
  assert.equal(data.candidates.length, 3);
  state.close();
  const items = await collectNews(qid, { dbPath, load, now, media: false });
  assert.deepEqual(items.map(i => i.title), titles);
  pages.delete(urls[1]);
  assert.equal((await collectNews(qid, { dbPath, load, now, media: false })).length, 1);
  assert.equal(calls, 1);
});

test('sitemap and list require canonical and dated recent articles, ignoring modification time', async () => {
  const { load, pages } = fixture();
  for (const source of [{ kind: 'sitemap', url: map }, { kind: 'list', url: list }]) {
    assert.equal((await verifiedItems(source, identity(qid), load, now)).length, 2);
  }
  pages.set(urls[0], pages.get(urls[0]).replace(published, '2024-12-12'));
  pages.set(urls[1], pages.get(urls[1]).replace(urls[1], 'https://other.edu/news/second-paper'));
  assert.deepEqual(await verifiedItems({ kind: 'sitemap', url: map }, identity(qid), load, now), []);
});

test('reject other models, URLs, extra keys, kind changes and invented candidate numbers', async () => {
  assert.equal(allowedModel, model);
  for (const reply of [
    { model: 'other/model', value: { picks } }, { model, value: { picks: [{ id: 1, kind: 'list' }] } },
    { model, value: { picks: [{ ...picks[0], url: feed }] } }, { model, value: { picks: [{ id: 7, kind: 'feed' }] } },
    { model, value: { picks: [...picks, ...picks] } }, { model, value: 'bad json' },
  ]) {
    const state = openState(':memory:');
    const [result] = await discoverBatch([qid], { state, now, ...fixture(), infer: async () => reply });
    assert.equal(result.status, 'deferred');
    assert.equal(state.read(qid).active, undefined);
    assert.ok(result.nextRetry > now);
    state.close();
  }
});

test('rate limit stops a batch, persists cooldown, and keeps the previous source', async () => {
  const state = openState(':memory:');
  const active = { kind: 'list', url: list, model };
  state.update(qid, () => ({ active, sourceFailures: 3 }));
  const options = { state, now, ...fixture(), infer: async () => {
    throw Object.assign(Error('quota'), { status: 429, retryAfterMs: day });
  } };
  const results = await discoverBatch([qid, 'Q218506'], options);
  assert.equal(results.length, 1);
  assert.equal(results[0].nextRetry, now + day);
  assert.equal(state.read(qid).failures, 1);
  assert.deepEqual(state.read(qid).active, active);
  assert.deepEqual(await discoverBatch([qid], options), []);
  assert.equal((await collectNews(qid, options)).length, 2);
  state.close();
});

test('one sample quarantines and stale or failing sources become eligible', async () => {
  const state = openState(':memory:');
  const { load, pages } = fixture();
  pages.delete(urls[1]);
  const [result] = await discoverBatch([qid], { state, now, load, infer: async () => ({model,value:{picks}}) });
  assert.equal(result.status, 'quarantined');
  assert.equal(state.read(qid).active, undefined);
  assert.equal(needsDiscovery('Q41506', {}, now), false);
  assert.ok(needsDiscovery('Q41506', { latestPublished: now - 15 * day }, now));
  assert.ok(needsDiscovery('Q41506', { emptySince: now - 8 * day }, now));
  assert.ok(needsDiscovery('Q41506', { sourceFailures: 3 }, now));
  state.close();
});

test('reject private IPs, suspicious paths and redirects before following them', async () => {
  for (const address of ['127.0.0.1', '10.0.0.1', '169.254.169.254', '172.20.1.1', '192.168.0.1', '::1', '::ffff:127.0.0.1']) {
    assert.equal(publicIP(address), false);
  }
  for (const url of ['https://127.1/news', 'https://[::1]/news', 'http://yale.edu', 'https://x@yale.edu',
    'https://yale.edu/news%2fsecret', 'https://yale.edu:8443/news']) assert.equal(safeURL(url), undefined);
  let calls = 0;
  await assert.rejects(inspectCandidates(qid, async () => {
    calls++;
    throw Object.assign(Error('redirect'), { status: 301, location: 'https://evil.org/' });
  }));
  assert.equal(calls, 1);
});

test('EurekAlert cards require both exact institute and school contact domain', () => {
  const school = identity(qid);
  const card = '<article class="post"><a href="/news-releases/123"><span class="author">Yale University</span></a></article>';
  const article = '<h1 class="page_title">Research</h1><p class="meta_institute">Yale University</p>'
    + '<div class="release_date"><time>15-Dec-2026</time></div><div class="contact-info"><a href="mailto:press@yale.edu">Email</a></div>';
  assert.deepEqual(releases(card, school), ['/news-releases/123']);
  assert.equal(readRelease(article, 'url', school).date, '2026-12-15');
  assert.equal(readRelease(article.replace('yale.edu', 'yale.edu.evil.org'), 'url', school), undefined);
  assert.equal(readRelease(article.replace('Yale University', 'Yale'), 'url', school), undefined);
});

test('honour robots exclusions and crawl delay for dynamically discovered URLs', () => {
  const rules = 'User-agent: *\nDisallow: /private/\nDisallow: /*/draft$\nCrawl-delay: 3\n'
    + 'User-agent: Other\nDisallow: /';
  assert.equal(crawlRules(rules, '/news/'), 3000);
  assert.throws(() => crawlRules(rules, '/private/news'));
  assert.throws(() => crawlRules(rules, '/news/draft'));
  assert.throws(() => crawlRules('User-agent: UniversityRankNews\nDisallow: /', '/news/'));
});

test('batch skips unknown schools, enforces limit and does not lose successful results on model failure', async () => {
  const state = openState(':memory:');
  const { load } = fixture();
  const options = { state, now, load, limit: 1, infer: async () => ({ model, value: { picks } }) };
  const results = await discoverBatch(['Q0', qid, 'Q218506'], options);
  assert.equal(results.length, 1);
  assert.equal(results[0].qid, qid);
  const evidence = state.read(qid).active.evidence;
  for (let i = 0; i < 3; i++) {
    await collectNews(qid, { state, now, media: false, load: async () => { throw Error('offline'); } });
  }
  assert.equal(state.read(qid).sourceFailures, 3);
  const deferred = await discoverBatch([qid], { ...options, now: now + 2 * day,
    infer: async () => { throw Error('offline'); } });
  assert.equal(deferred[0].status, 'deferred');
  assert.deepEqual(state.read(qid).active.evidence, evidence);
  state.close();
});

test('cached responses and origin backoff survive independent callers', () => {
  const state = openState(':memory:');
  state.remember(home, 'ok');
  assert.equal(state.cached(home), 'ok');
  state.reserve('yale.edu', Date.now());
  state.remember(list, null, { status: 429, retryAfterMs: 120000 });
  assert.throws(() => state.cached(list), { status: 429 });
  assert.throws(() => state.reserve('yale.edu', Date.now()), /backoff/);
  state.close();
});

test('all catalog rows including unchecked and unavailable schools stay in the denominator', () => {
  const summary = report(inventory());
  assert.equal(summary.total, 1000);
  assert.equal(summary.unchecked, 1000);
  assert.equal(summary.coverage, '0/1000');
  assert.equal(Object.values(summary.byStatus).reduce((a, b) => a + b), 1000);
  for (const row of summary.rows) {
    for (const config of row.configs) assert.ok(identity(row.id)?.owns(config.url), row.id);
  }
});

test('article dates require an unambiguous published field and a matching H1', async () => {
  const {load,pages} = fixture();
  const source = { kind:'list', url:list };
  pages.set(urls[0], pages.get(urls[0]).replace(published,'December 16, 2026')
    .replace('<h1>', '<h1>Newsroom</h1><h1>'));
  const article = pages.get(urls[1]).replace(/<meta property="article:published_time".*?>/,
    '<article><p class="article-published">This article was published on <time datetime="' + published + '">Dec 15</time></p></article>');
  pages.set(urls[1],article);
  assert.equal((await verifiedItems(source,identity(qid),load,now)).length,2);
  pages.set(urls[0],pages.get(urls[0]).replace('December 16','November 31'));
  pages.set(urls[1],article.replace('published on','updated on'));
  assert.deepEqual(await verifiedItems(source,identity(qid),load,now),[]);
});

test('only a same-origin slash redirect is accepted and article canonical still has to match', async () => {
  const {load} = fixture();
  const url = list.slice(0,-1);
  const read = location => async link => {
    if (link === url) throw Object.assign(Error('redirect'), {status:301,location});
    return load(link);
  };
  const run = location => verifiedItems({kind:'list',url},identity(qid),read(location),now);
  assert.equal((await run(list)).length,2);
  for (const target of ['https://news.yale.edu/news/',list+'?q=x','/login/', 'https://127.0.0.1/news/'])
    await assert.rejects(run(target), /redirect/);
});

test('independent claims skip live leases and a late completion cannot overwrite newer evidence', async t => {
  const dir=mkdtempSync(join(tmpdir(),'news-lease-'));
  const path=join(dir,'lease.sqlite');
  const state=openState(path), other=openState(path);
  t.after(()=>{ state.close(); other.close(); rmSync(dir,{recursive:true}); });
  const {load}=fixture();
  const [old]=await discoverBatch([qid],{state,load,now,infer:async ()=>{
    const options={state:other,load,infer:async()=>({model,value:{picks}})};
    assert.deepEqual(await discoverBatch([qid],{...options,now:now+1}),[]);
    assert.equal((await discoverBatch([qid],{...options,now:now+610000}))[0].status,'active');
    throw Error('late error');
  }});
  assert.equal(old.reason,'lease-lost');
  assert.equal(state.read(qid).active.evidence.length,2);
  assert.equal(state.read(qid).failures,0);
});

for (const historicalEvent of [false, true]) {
  test(`offline recheck rejects unbound picks ${historicalEvent ? 'with a legacy event' : 'without events'}`, async t => {
    const state = openState(':memory:');
    t.after(() => state.close());
    const { load, pages } = fixture();
    const candidates = await inspectCandidates(qid, load);
    const ranked = { status:'quarantined', reason:'insufficient-evidence', attemptedAt:now,
      candidates, picks:[candidates[0]], nextRetry:now+day, model };
    if (historicalEvent) {
      state.update(qid, () => ({ startedAt:now, leaseToken:'old', leaseUntil:now+600000 }));
      state.progress(qid, 'old', 'model', { started:true });
      Object.assign(ranked, { phase:'evidence', leaseToken:null, leaseUntil:0 });
    }
    state.update(qid, () => ranked);
    for (const [url,body] of pages) state.remember(url,body);
    const before = state.read(qid);
    assert.equal(await recheckCached(state,qid,now+1),false);
    assert.deepEqual(state.read(qid),before);
  });
}

test('offline parser recheck requires approved picks, fresh cached robots and two valid articles', async t => {
  const root = mkdtempSync(join(tmpdir(), 'news-recheck-'));
  const dbPath = join(root, 'state.sqlite');
  const state = openState(dbPath);
  const db = new DatabaseSync(dbPath);
  t.after(() => { db.close(); state.close(); rmSync(root, { recursive:true }); });
  const { options, lanes, posts, settle } = await gateway(t,root,dbPath,[{picks}]);
  const { load, pages } = fixture();
  const discover = at => discoverBatch([qid], { state, now:at, load, infer:lanes('discovery') });
  const second = pages.get(urls[1]);
  pages.delete(urls[1]);
  const [first] = await discover(now);
  assert.equal(first.reason,'awaiting-settlement');
  const { task } = db.prepare('SELECT task FROM discovery_turns').get();
  const receipt = await runModel({key:task},{...options,action:'lookup'});
  await settle(task,receipt.requestIds[0]);
  const at = first.nextRetry;
  assert.equal((await discover(at))[0].reason,'insufficient-evidence');
  const ranked = state.read(qid);
  const recheck = (time = at+1) => recheckCached(state,qid,time,options);
  for (const [url,body] of pages) if (url !== home+'robots.txt') state.remember(url,body);
  await assert.rejects(recheck(),/Robots check failed/);
  assert.deepEqual(state.read(qid),ranked);
  state.remember(home+'robots.txt',pages.get(home+'robots.txt'));
  assert.equal(await recheck(),false);
  state.remember(urls[1],second);
  state.update(qid,()=>({model:'other'}));
  assert.equal(await recheck(),false);
  state.update(qid,()=>({model, picks:[ranked.candidates[1]]}));
  const changed = state.read(qid);
  assert.equal(await recheck(),false);
  assert.deepEqual(state.read(qid),changed);
  state.update(qid,()=>ranked);
  assert.equal(await recheck(at+day),false);
  assert.equal(await recheck(at+900000),false);
  assert.equal(await recheck(at-1),false);
  assert.deepEqual(state.read(qid),ranked);
  assert.equal(await recheck(),true);
  assert.equal(state.read(qid).active.evidence.length,2);
  assert.equal(await recheck(at+2),false);
  assert.equal(posts.length,1);
});

test('reject disallowed event sitemaps before probing or ranking them', async()=>{
  const {load,pages}=fixture();
  pages.set(home+'robots.txt','Sitemap: '+home+'sitemap.news-events.xml');
  const links=await inspectCandidates(qid,async url=>{
    if(url.includes('events')) throw Object.assign(Error('unexpected probe'),{status:429});
    return load(url);
  });
  assert.ok(!links.some(l=>l.kind==='sitemap'));
});
