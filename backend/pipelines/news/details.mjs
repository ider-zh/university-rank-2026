import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';
import { parse } from 'ultrahtml';
import { querySelector as one, querySelectorAll as all } from 'ultrahtml/selector';
import { decodeHTML } from 'entities';
import { clean, identity, reloadRoster, schools } from './discovery/catalog.mjs';
import { sources, secondary, supplements, parseFeed, parseList, text } from './discovery/sources.mjs';
import { articleURL, timestamp } from './discovery/items.mjs';
import { downloader, safeURL } from './discovery/network.mjs';
import { openState } from './discovery/state.mjs';

function plain(value) {
  if (typeof value !== 'string' || value.length > 8192) return '';
  const decoded = decodeHTML(decodeHTML(value));
  if (/<(script|style|iframe)\b/i.test(decoded)) return '';
  return clean(decoded.replace(/<[^>]*>/g,' ').replace(/[\x00-\x1f\u202a-\u202e]/g, ' '));
}
const comparable = v => plain(v).toLowerCase().replace(/[^\p{L}\p{N}]/gu,'');

function byline(value, item) {
  const name = plain(value).split(/\s*[|｜]\s*/)[0].replace(/^by\s+|^(作者|记者|文)[：:]\s*/i,'').trim();
  if (!name || name.length > 80 || comparable(name) === comparable(item.source)
    || /^[A-Z]{2,} /.test(name) || /^(U\. |Por )|newroom|bureau|media|public affairs/i.test(name)
    || /(?:photo|credit|image|editor|researcher|corresponding|paper|study author|staff|admin|press|news|department|university|college|school|institute|team|office|communications?|图片|摄影|编辑|新闻|学院|大学|图文|研究者|论文|https?:|@)/i.test(name)) return;
  if (/^[\p{Script=Han}·]{2,10}$/u.test(name) ||
    /^[\p{L}\p{M}.'’\-]+(?: +[\p{L}\p{M}.'’\-]+){1,6}$/u.test(name)) return name;
}

function excerpt(value, item) {
  let s = plain(value);
  if (s.startsWith(item.title)) s = s.slice(item.title.length).replace(/^[\s:—–,，。-]+/,'');
  if (s.length < 25 || comparable(s) === comparable(item.title) || comparable(s) === comparable(item.source)
    || /^(By |Por )|^.{1,28}, \d{1,2} [A-Za-z]+ 20\d\d$/i.test(s)
    || /https?:|subscribe|click here|read more|the post .* appeared|all rights reserved|cookie policy|welcome to |版权所有|点击查看|点击进入|阅读原文|新闻门户|请登录|<|>/i.test(s)) return;
  if (s.length > 420) {
    const cut = s.slice(0,420).match(/^.*[。！？]|^.*[.!?](?=\s)/u)?.[0];
    if (!cut || cut.length < 40) return;
    s = cut;
  }
  return s;
}

export function extractDetails(html, item, rss = {}) {
  let summary, author;
  if (html) {
    const doc = parse(html);
    const meta = new Map(all(doc,'meta').map(({attributes:a}) =>
      [(a.name || a.property || '').toLowerCase(), a.content]));
    const heading = [text(one(doc,'h1')), meta.get('og:title'), text(one(doc,'title'))];
    const canonical = all(doc,'link').find(n => n.attributes.rel === 'canonical')?.attributes.href;
    const matches = heading.some(h => comparable(h).includes(comparable(item.title)));
    if (matches && (!canonical || safeURL(canonical,item.url)?.href.replace(/\/$/,'') === item.url.replace(/\/$/,''))) {
      const summaries = [meta.get('description'),meta.get('og:description'),meta.get('twitter:description')];
      const authors = [];
      // An editorial byline outranks the CMS account that published the page.
      for (const selector of ['.byline-authorname','li.author a','.news-author .mr-3','.news-article--author','.wp-block-post-author__name',
        '.byline','.article-byline','a[rel="author"]']) {
        const by = plain(text(one(doc,selector)));
        authors.push(selector === '.news-author .mr-3' ? by.split(',')[0] : by);
      }
      authors.push(meta.get('author'),meta.get('og:author'));
      for (const script of all(doc,'script')) {
        if (script.attributes.type !== 'application/ld+json') continue;
        try {
          const data = JSON.parse(script.children[0]?.value);
          for (const node of [data['@graph'] ?? data].flat()) {
            if (!['NewsArticle','Article'].includes(node?.['@type'])
              || (node.headline && comparable(node.headline) !== comparable(item.title))) continue;
            summaries.push(node.description);
            const people = [node.author].flat();
            if (people.length === 1 && people[0]?.['@type'] === 'Person') authors.push(people[0].name);
          }
        } catch { /* Optional structured metadata. */ }
      }
      for (const selector of ['.article-deck','.article-subtitle','.standfirst','.news-article--subheading']) {
        summaries.push(text(one(doc,selector)));
      }
      summary = summaries.map(v => excerpt(v,item)).find(Boolean);
      author = authors.map(v => byline(v,item)).find(Boolean);
    }
  }
  return {summary: summary || excerpt(rss.summary,item), author};
}

export function listExcerpt(rows, profile, item) {
  const row = rows.find(r => articleURL(r.url, profile) === item.url &&
    clean(r.title) === item.title && timestamp(r.date) === Date.parse(item.publishedAt));
  return excerpt(row?.summary, item);
}

export async function enrich(stopping = () => false) {
  reloadRoster();
  const db = new DatabaseSync(process.env.NEWS_DB);
  db.exec('PRAGMA busy_timeout=5000');
  const state = openState();
  try {
    const groups = new Map();
    const rows = db.prepare("SELECT n.* FROM news n LEFT JOIN news_details i ON n.qid=i.qid AND n.url=i.url " +
      "AND n.title=i.original WHERE n.status='approved' AND coalesce(i.next,0)<=? " +
      "ORDER BY i.next IS NULL DESC,n.publishedAt DESC").all(Date.now());
    for (const row of rows) {
      if (!schools.has(row.qid)) continue;
      const target = safeURL(row.url);
      if (!target || target.search || (row.sourceType === 'official' ? !identity(row.qid)?.owns(row.url)
        : !['www.futurity.org','www.eurekalert.org'].includes(target.hostname))) continue;
      const group = groups.get(target.hostname) || [];
      if (group.length < 5) group.push(row);
      groups.set(target.hostname,group);
    }
    const queue = [...groups.values()];
    const put = db.prepare('INSERT INTO news_details VALUES(?,?,?,?,?,?) ON CONFLICT DO UPDATE SET ' +
      'summary=coalesce(summary,excluded.summary),author=coalesce(author,excluded.author),next=excluded.next');
    async function processHost() {
      while (queue.length) {
        const items = queue.shift();
        const load = downloader(state,12);
        const feeds = new Map();
        for (const item of items) {
          if (stopping()) return;
          reloadRoster();
          if (!schools.has(item.qid)) continue;
          let html, data = {};
          const extra = supplements.get(item.qid) || [];
          const listing = extra.find(p => p.name === item.source);
          if (listing?.teaser) {
            // Use the dated card. Some article descriptions contain a site-wide funding notice.
            if (!feeds.has(listing.list)) {
              try { feeds.set(listing.list, parseList(await load.discovered(listing.list), listing)); }
              catch { feeds.set(listing.list, []); }
            }
            data.summary = listExcerpt(feeds.get(listing.list), listing, item);
          } else {
            try { html = await load.discovered(item.url); } catch { /* Use verified feed data if available. */ }
            try { data = extractDetails(html,item); } catch { /* Bad markup stays out of the API. */ }
          }
          if (!data.summary) {
            const profile = [sources.get(item.qid),secondary.get(item.qid),...extra].find(p => p?.feed && p.name === item.source);
            if (profile) {
              if (!feeds.has(profile.feed)) {
                const read = listing ? load.discovered : load;
                try { feeds.set(profile.feed,parseFeed(await read(profile.feed),{details:true})); }
                catch { feeds.set(profile.feed,[]); }
              }
              const rss = feeds.get(profile.feed).find(r => articleURL(r.url,profile) === item.url
                && comparable(r.title) === comparable(item.title));
              const fallback = extractDetails(null,item,rss);
              data.summary ||= fallback.summary;
            }
          }
          const retry = html || data.summary ? 30 * 86400000 : 6 * 3600000;
          put.run(item.qid,item.url,item.title,data.summary ?? null,data.author ?? null,Date.now()+retry);
        }
      }
    }
    await Promise.all([processHost(),processHost(),processHost()]);
    // Reject site-wide boilerplate repeated under unrelated headlines.
    db.exec("UPDATE news_details SET summary=NULL WHERE (qid,summary) IN " +
      "(SELECT qid,summary FROM news_details WHERE summary IS NOT NULL GROUP BY qid,summary HAVING count(DISTINCT original)>1)");
  } finally { state.close(); db.close(); }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) await enrich();
