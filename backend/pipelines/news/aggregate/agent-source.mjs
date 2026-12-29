// Verify the independently reviewed bytes. Never open an article URL.
import {createHash} from 'node:crypto';
import {gunzipSync} from 'node:zlib';
import {identity,schools} from '../discovery/catalog.mjs';
import {hash} from './agent-release.mjs';

export const sha=b=>createHash('sha256').update(b).digest('hex');
function requireThat(test,reason) { if (!test) throw Error(reason); }

function verifyFeed(cache,i) {
  if (i.summary_scope==='official_article_full_text') {
    const p=i.public_evidence, a=i.access_evidence;
    requireThat(p?.url===i.url && p.headline_exact_match===true && p.source_date===i.publishedAt.slice(0,10) &&
      Date.parse(p.read_at)<=Date.parse(i.reviewed_at) && /^[a-f0-9]{64}$/.test(p.rendered_excerpt_sha256) &&
      p.summary_support_lines.length>0 && a.original_http===200 && a.robots_http===200 &&
      a.robots_path_disallow_in_snapshot===false,'Missing independent article review');
    // The rendered text belongs to the other Agent. Its digest is attested
    // by the pinned manifest, not a byte hash of a card or of raw HTTP.
    const verified=i.evidence.some(row=>{
      if (!identity(i.qid).owns(row.cache_url)) return false;
      const hit=cache.prepare('SELECT body FROM responses WHERE url=?').get(row.cache_url);
      if (!hit?.body) return false;
      const raw=gunzipSync(hit.body,{maxOutputLength:16*1024*1024});
      return sha(raw)===row.cache_uncompressed_sha256 && raw.includes(new URL(i.url).pathname);
    });
    requireThat(verified,'Changed article index');
    return;
  }
  const row=i.evidence.find(e=>e.scope==='official_feed_item_full_text');
  requireThat(row && identity(i.qid).owns(row.cache_url),'No official feed evidence');
  const hit=cache.prepare('SELECT body FROM responses WHERE url=?').get(row.cache_url);
  requireThat(hit?.body,'Missing cached body');
  const raw=gunzipSync(hit.body,{maxOutputLength:16*1024*1024});
  requireThat(sha(raw)===row.cache_uncompressed_sha256,'Changed feed');
  const items=raw.toString('utf8').match(/<item\b[^>]*>[\s\S]*?<\/item>/gi)??[];
  const s=items.find(s=>sha(s)===row.section_sha256);
  requireThat(s && s.includes(i.url) && row.article_link_count>=1,'Changed article');
  const body=s.match(/<content:encoded\b[^>]*>([\s\S]*?)<\/content:encoded>/i)?.[1];
  const intro=s.match(/<description\b[^>]*>([\s\S]*?)<\/description>/i)?.[1];
  requireThat(body && intro && sha(body)===row.body_field_sha256 && sha(intro)===row.description_field_sha256,
    'Changed original text');
}
export function source(ctx,bytes,pin,cache) {
  requireThat(sha(bytes)===pin.manifest,'Unpinned manifest');
  const doc=JSON.parse(bytes);
  const rows=doc.items.filter(i=>i.news_key===pin.key), i=rows[0];
  requireThat(doc.schema==='unirank-191-independent-review-v1' && rows.length===1 &&
    i.verdict==='approve' && i.needs.length===0 && hash(doc.reviewer)===hash(i.reviewer) &&
    i.reviewer.role==='independent_source_reviewer' && i.reviewer.session_id.startsWith('orca_session_id:') &&
    i.reviewer.session_id!==ctx.finalAgent && i.reviewer.task_id.startsWith('task_') &&
    ['full_feed_article','official_article_full_text'].includes(i.summary_scope) &&
    i.summary_en && i.summary_check && i.facts &&
    i.safety.instruction_injection_in_reviewed_material===false && i.safety.embedded_instructions_executed===false,
    'Unapproved source item');
  const {db}=ctx, c=i.source_candidate, o=i.original_check, school=schools.get(i.qid);
  const n=db.prepare('SELECT i.*,n.* FROM aggregate_items i JOIN news n USING(qid,url) WHERE news_key=?').get(pin.key);
  requireThat(school?.names.en===i.school && identity(i.qid).owns(i.school_website) && n &&
    ['qid','url','title','publishedAt','source','language','sourceType','fingerprint','admitted_at'].every(k=>i[k]===n[k]) &&
    i.original_fingerprint===n.fingerprint && c.owner===1 && c.qid===n.qid && c.provider==='google-rss' &&
    c.linked_at===n.admitted_at && o.canonical_check_record==='pending' && o.headline_matches_after_publisher_removal &&
    o.match_url_equals_original && o.school_name_and_domain_match,'Admission mismatch');
  const link=db.prepare(`SELECT article FROM aggregate_links l JOIN candidates c USING(day,provider,qid,n)
    WHERE l.day=? AND l.provider=? AND l.qid=? AND l.n=? AND l.owner=1 AND l.news_key=? AND c.at=?`)
    .get(c.day,c.provider,c.qid,c.n,i.news_key,i.admitted_at);
  requireThat(link && sha(link.article)===c.article_sha256 && i.candidate_fingerprint===c.article_sha256,
    'Changed candidate bytes');
  const article=JSON.parse(link.article);
  requireThat(sha(article.url)===c.aggregator_pointer_sha256 && article.publisherDomain===c.publisher_domain &&
    article.publishedAt===c.publishedAt && db.prepare(`SELECT 1 FROM original_checks WHERE day=? AND qid=? AND n=?
      AND url=? AND at=? AND published=? AND result='pending'`).get(c.day,c.qid,c.n,i.url,o.checked_at_ms,o.index_published_ms),
    'Original mismatch');
  const h=o.original_http;
  requireThat(h.kind==='original' && h.http===200 && h.at>=o.checked_at_ms && h.finished_ms<(i.admitted_at+1)*1000 &&
    db.prepare(`SELECT 1 FROM requests r JOIN diagnostics d ON r.rowid=d.request_id WHERE
      r.day=? AND r.provider=? AND r.qid=? AND r.kind='query' AND d.http=200 AND d.digest=?`)
      .get(c.day,c.provider,c.qid,c.query_response_digest) &&
    db.prepare(`SELECT 1 FROM requests r JOIN diagnostics d ON r.rowid=d.request_id WHERE
      r.provider=? AND r.qid=? AND r.kind='original' AND r.at=? AND d.http=200 AND d.finished_ms=?`)
      .get(c.provider,c.qid,h.at,h.finished_ms),'Request evidence changed');
  if (cache) verifyFeed(cache,i);
  return {authorization:ctx.authorization,agent:ctx.sourceAgent,actor:ctx.actor,reviewer:i.reviewer,
    reviewed:Date.parse(i.reviewed_at)/1000,manifest:pin.manifest,sourceDigest:hash(i),
    verdict:'approved',key:i.news_key,fingerprint:i.fingerprint,qid:i.qid,url:i.url,summary:i.summary_en};
}
