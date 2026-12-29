// Owner-only single-item path. An approval and a release are distinct decisions.
// No timers, network discovery, source fetching or automatic retry.
import {createHash} from 'node:crypto';
import {userInfo} from 'node:os';
import {canonicalURL} from '../discovery/aggregate.mjs';
import {identity, schools} from '../discovery/catalog.mjs';

import {model,newsModel,readReceipt,taskFor} from '../../../agents/news/model.mjs';
import {initTranslations} from '../translation-ledger.mjs';
import * as policy from '../translation-policy.mjs';
export const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const sha=x=>typeof x==='string' && /^[0-9a-f]{64}$/.test(x);
const targets=['zh','ja'];
const kinds=['title','summary'];
const sec=()=>Math.floor(Date.now()/1000);
function check(ok,reason) { if (!ok) throw Error(reason); }
function insert(db,sql,...params) { check(db.prepare(sql).run(...params).changes===1,'Unexpected write'); }
function transaction(db,fn) {
  db.exec('BEGIN IMMEDIATE');
  try { const result=fn(); db.exec('COMMIT'); return result; }
  catch (e) { if (db.isTransaction) db.exec('ROLLBACK'); throw e; }
}
function text(s,max) {
  return typeof s==='string' && s===s.trim() && s.length>0 && s.length<=max &&
    !/[\p{Cc}\p{Cf}<>\u2028\u2029]|https?:\/\/|www\./iu.test(s.normalize('NFKC'));
}
function installPrivate(db) {
  db.exec(`CREATE TABLE IF NOT EXISTS aggregate_agent_sources(
    news_key TEXT PRIMARY KEY, evidence TEXT NOT NULL, binding TEXT NOT NULL, decided INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS aggregate_agent_drafts(
    news_key TEXT NOT NULL,kind TEXT NOT NULL,call TEXT UNIQUE NOT NULL,body TEXT NOT NULL,
    body_hash TEXT NOT NULL,PRIMARY KEY(news_key,kind));`);
}
// Only the hash of the item is reserved here. The older publication tool must
// roll back if used on one of these items, even before translations exist.
function reserve(live,k,binding) {
  transaction(live,()=>{
    live.exec(`CREATE TABLE IF NOT EXISTS aggregate_agent_gate(
      news_key TEXT PRIMARY KEY,binding TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS aggregate_agent_releases(
      news_key TEXT PRIMARY KEY,binding TEXT NOT NULL,draft TEXT NOT NULL,
      decision TEXT NOT NULL,released INTEGER NOT NULL,prior_refresh TEXT);
      CREATE TRIGGER IF NOT EXISTS require_agent_release BEFORE INSERT ON aggregate_publications
      WHEN EXISTS (SELECT 1 FROM aggregate_agent_gate g WHERE g.news_key=NEW.news_key)
        AND NOT EXISTS (SELECT 1 FROM aggregate_agent_releases r JOIN aggregate_agent_gate g
          USING(news_key,binding) WHERE r.news_key=NEW.news_key AND r.released=NEW.released_at)
      BEGIN SELECT raise(ABORT,'Trilingual approval required'); END;`);
    live.prepare('INSERT OR IGNORE INTO aggregate_agent_gate VALUES(?,?)').run(k,binding);
    gate(live,k,binding);
  });
}
function gate(live,k,binding) {
  check(live.prepare('SELECT 1 FROM aggregate_agent_gate WHERE news_key=? AND binding=?').get(k,binding)
    && live.prepare("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='require_agent_release'").get(),'Release gate mismatch');
}
function evidence(ctx,e) {
  const {db,live}=ctx, k=e.key;
  check(sha(k) && sha(e.fingerprint) && sha(e.sourceDigest) && sha(e.manifest) &&
    ctx.authorization && e.authorization===ctx.authorization && e.verdict==='approved' && e.agent===ctx.sourceAgent &&
    /^dispatch:ctx_[\da-f]+$/.test(e.agent),'Unverified source approval');
  const n=db.prepare('SELECT i.*,n.* FROM aggregate_items i JOIN news n USING(qid,url) WHERE news_key=?').get(k);
  check(n && n.fingerprint===e.fingerprint && n.qid===e.qid && n.url===e.url &&
    n.fingerprint===hash([n.qid,n.url,n.title,n.publishedAt,n.source,n.language,n.sourceType]) &&
    k===hash([n.qid,canonicalURL(n.url)]) && n.sourceType==='official' &&
    /^en(?:-|$)/.test(n.language) && identity(n.qid)?.owns(n.url) && n.url.startsWith('https://') &&
    Number.isSafeInteger(e.reviewed) && n.admitted_at<=e.reviewed && e.reviewed<=sec() &&
    Date.parse(n.publishedAt)<=n.admitted_at*1000 && text(n.title,1024) && text(e.summary,2400) &&
    e.summary!==n.title && e.summary.length>=30 && /[a-z]/i.test(e.summary) &&
    !/[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u.test(e.summary+n.title),'Source drift');
  const links=db.prepare(`SELECT l.*,c.result,c.reason,c.at,c.article FROM aggregate_links l
    LEFT JOIN candidates c USING(day,provider,qid,n) WHERE news_key=? ORDER BY day,provider,qid,n`).all(k);
  const owners=links.filter(l=>l.owner===1), o=owners[0];
  check(owners.length===1 && o.provider==='google-rss' && o.at===n.admitted_at &&
    links.every(l=>l.qid===n.qid && l.at===l.linked_at && l.at>=n.admitted_at &&
      (l.owner ? l.result==='added' && l.reason==='pending' : l.result==='duplicate' && l.reason==='review')),
    'Missing linked admission');
  const a=JSON.parse(o.article);
  const proof=db.prepare(`SELECT m.at matched,o.at checked,m.published FROM original_matches m
    JOIN original_checks o USING(day,qid,n,url,published)
    WHERE m.day=? AND m.qid=? AND m.n=? AND m.url=? AND m.reason='matched' AND o.result='pending'`)
    .all(o.day,o.qid,o.n,n.url);
  check(proof.length===1 && proof[0].matched<=proof[0].checked && proof[0].checked<1000*(o.at+1) &&
    a.publisherDomain===new URL(n.url).hostname.replace(/^www\./,'') &&
    [Date.parse(a.publishedAt),proof[0].published].every(t=>Math.abs(t-Date.parse(n.publishedAt))<=86400000),
    'Original check missing');
  const since=live.prepare('SELECT since FROM aggregate_coverage WHERE id=1').get()?.since;
  check(Number.isSafeInteger(since) && since===ctx.since && since<=n.admitted_at,'Coverage changed');
  const binding=hash([e,n.admitted_at,links,proof,schools.get(n.qid).names.en,since]);
  return {n,k,binding,links,channels:[...new Set(links.map(l=>l.provider==='gdelt'?'gdelt':'googleNews'))].sort()};
}
function available(live,n,e) {
  const canonical=canonicalURL(n.url);
  check(!live.prepare('SELECT qid,url,title FROM news').all().some(r=>
    canonicalURL(r.url)===canonical || (r.qid===n.qid && r.title===n.title)) &&
    !live.prepare('SELECT 1 FROM news_details WHERE url=? OR (qid=? AND summary=?)').get(n.url,n.qid,e.summary) &&
    !live.prepare('SELECT 1 FROM aggregate_publications WHERE news_key=?').get(e.key),'Existing formal content');
  for (const [table,original] of [['news_titles',n.title],['news_summaries',e.summary]])
    check(!live.prepare('SELECT 1 FROM '+table+' WHERE qid=? AND original=? AND language=?')
      .get(n.qid,original,n.language),'Existing translation');
}
function approved(ctx,e) {
  const item=evidence(ctx,e),{db,live}=ctx,{n,k,binding,links}=item;
  gate(live,k,binding);
  const s=db.prepare(`SELECT s.*,r.reviewed_at FROM aggregate_agent_sources s
    JOIN aggregate_reviews r USING(news_key) JOIN aggregate_review_audit a USING(news_key,reviewed_at,verdict)
    WHERE news_key=? AND r.verdict='approved' AND a.reviewer=? AND a.fingerprint=?`).get(k,e.agent,n.fingerprint);
  check(s && s.evidence===JSON.stringify(e) && s.binding===binding && s.decided===s.reviewed_at &&
    n.status==='approved' && db.prepare('SELECT count(*) n FROM aggregate_evidence WHERE news_key=?').get(k).n===links.length,
    'Agent review missing or changed');
  return {...item,decided:s.decided};
}
export function inspectSource(ctx,e) {
  const {n}=evidence(ctx,e);
  check(n.status==='pending','Already decided');
  available(ctx.live,n,e);
  return 'eligible';
}
export function approve(ctx,e) {
  const {db,live}=ctx;
  return transaction(db,()=>{
    const {n,k,binding}=evidence(ctx,e);
    if (db.prepare('SELECT 1 FROM aggregate_reviews WHERE news_key=?').get(k)) {
      approved(ctx,e);
      return 'already-approved';
    }
    check(n.status==='pending' && !db.prepare('SELECT 1 FROM aggregate_review_audit WHERE news_key=?').get(k),'Prior decision');
    available(live,n,e);
    installPrivate(db);
    reserve(live,k,binding);
    const at=sec();
    insert(db,'INSERT INTO aggregate_agent_sources VALUES(?,?,?,?)',k,JSON.stringify(e),binding,at);
    insert(db,'INSERT INTO aggregate_review_audit VALUES(?,?,?,?,?,?)',k,userInfo().username,e.agent,n.fingerprint,at,'approved');
    insert(db,'INSERT INTO aggregate_reviews VALUES(?,?,?)',k,'approved',at);
    insert(db,"UPDATE news SET status='approved' WHERE qid=? AND url=? AND status='pending'",n.qid,n.url);
    approved(ctx,e);
    return 'approved';
  });
}
const keyFor=(n,e,kind)=>[n.qid,kind==='title'?n.title:e.summary,n.language];
const callId=(k,kind)=>'agent191-'+hash([k,kind]);
function checked(ctx,n,e,kind,values) {
  const src=keyFor(n,e,kind);
  const result={en:src[1]};
  for (const t of targets) {
    const v=policy.validate(kind,src,t,values?.[t]);
    check(v.text && text(v.text,kind==='title'?1024:2400),'Translation rejected '+kind+' '+t+' '+v.reason);
    result[t]=v.text;
  }
  return result;
}
function usage(live,id,kind) {
  const r=live.prepare('SELECT * FROM translation_calls WHERE id=?').get(id);
  check(r && r.kind===kind && r.mode==='agent191' && r.started===1 && r.sent===1 &&
    sha(r.receipt) && r.finished>=r.created && [r.input,r.output].every(x=>Number.isSafeInteger(x)&&x>0) &&
    live.prepare('SELECT count(*) n FROM translation_calls WHERE receipt=?').get(r.receipt).n===1,
    'Unverified or duplicate usage');
  return r;
}
function draftPart(ctx,e,item,kind) {
  const {db,live}=ctx, {k,n,binding}=item;
  const id=callId(k,kind);
  const row=db.prepare('SELECT * FROM aggregate_agent_drafts WHERE news_key=? AND kind=?').get(k,kind);
  check(row && row.call===id,'Missing draft');
  const r=usage(live,id,kind);
  const value=checked(ctx,n,e,kind,JSON.parse(row.body));
  check(JSON.stringify(value)===row.body && hash([binding,value,r])===row.body_hash,'Draft changed');
  return {value,usage:r};
}
async function verifiedPart(ctx,e,item,kind) {
  const part=draftPart(ctx,e,item,kind);
  const {n,binding}=item;
  const task=hash(taskFor('aggregate-'+kind,n.qid,{locale:'ja,zh',revision:n.fingerprint,evidence:binding}));
  const response=await readReceipt(task,ctx.options);
  const jobs=[{key:keyFor(n,e,kind),targets}];
  const value=checked(ctx,n,e,kind,policy.align(jobs,response.value)?.[0]);
  check(response.receipt===part.usage.receipt && hash(value)===hash(part.value),'Unconfirmed draft');
  return part;
}
export async function translate(ctx,e,kind) {
  check(kinds.includes(kind),'Unknown target');
  const {db,live}=ctx, item=approved(ctx,e), {k,n,binding}=item;
  const id=callId(k,kind);
  if (db.prepare('SELECT 1 FROM aggregate_agent_drafts WHERE call=?').get(id)) {
    await verifiedPart(ctx,e,item,kind);
    return 'already-staged';
  }
  initTranslations(live);
  const jobs=[{key:keyFor(n,e,kind),targets}];
  const prompt=policy.promptFor(kind,jobs,schools.get(n.qid).names.en);
  const context={
    aggregate:true,locale:'ja,zh',revision:n.fingerprint,evidence:binding,
    check() { approved(ctx,e); available(live,n,e); },
  };
  const task=hash(taskFor('aggregate-'+kind,n.qid,context));
  const other=kind==='title'?'summary':'title';
  const hasOther=()=>live.prepare('SELECT 1 FROM translation_calls WHERE id=?').get(callId(k,other));
  const confirmed=hasOther() && !live.prepare('SELECT 1 FROM translation_calls WHERE id=?').get(id)
    ? await verifiedPart(ctx,e,item,other) : null;
  const prior=transaction(live,()=>{
    available(live,n,e);
    const previous=live.prepare('SELECT * FROM translation_calls WHERE id=?').get(id);
    if (previous) {
      const turn=live.prepare('SELECT task FROM translation_turns WHERE call=?').get(id);
      check(turn?.task===task,'Previous attempt: reconcile, never resend');
      return previous;
    }
    if (hasOther()) check(confirmed && hash(confirmed)===hash(draftPart(ctx,e,item,other)),'Unconfirmed prior translation');
    for (const target of targets)
      check(!live.prepare('SELECT 1 FROM translation_results WHERE job=?').get(hash([kind,...jobs[0].key,target])),
        'Existing translation history');
    insert(live,"INSERT INTO translation_calls(id,kind,mode,created) VALUES(?,?,'agent191',?)",id,kind,Date.now());
    insert(live,"INSERT INTO translation_turns VALUES(?,?)",id,task);
  });
  function record(event) {
    for (const field of ['started','sent']) if (event?.[field])
      insert(live,'UPDATE translation_calls SET '+field+'=1 WHERE id=? AND '+field+'=0',id);
    if (sha(event?.receipt))
      insert(live,'UPDATE translation_calls SET receipt=? WHERE id=? AND receipt IS NULL',event.receipt,id);
    if ([event?.input,event?.output].every(Number.isSafeInteger))
      insert(live,'UPDATE translation_calls SET input=?,output=? WHERE id=? AND input IS NULL',event.input,event.output,id);
  }
  let reply;
  try {
    reply=prior ? await readReceipt(task,ctx.options) : await newsModel(ctx.options)(prompt,kind,record,n.qid,context);
  } catch (err) {
    if (!prior && ['model-lease','model-backoff','dispatch-disabled'].includes(err.category)) {
      transaction(live,()=>{
        insert(live,'DELETE FROM translation_calls WHERE id=? AND started=0 AND sent=0 AND receipt IS NULL',id);
        insert(live,'DELETE FROM translation_turns WHERE call=?',id);
      });
      throw Error('Stopped before dispatch');
    }
    throw Error('Uncertain translation: reconcile');
  }
  check(reply.model===model && reply.key===task && sha(reply.receipt),'Wrong model');
  insert(live,`UPDATE translation_calls SET finished=coalesce(finished,?),receipt=?,input=?,output=?
    WHERE id=? AND (receipt IS NULL OR receipt=?) AND (input IS NULL OR input=? AND output=?)`,
    Date.now(),reply.receipt,reply.usage.input,reply.usage.output,id,reply.receipt,reply.usage.input,reply.usage.output);
  const r=usage(live,id,kind);
  const value=checked(ctx,n,e,kind,policy.align(jobs,reply.value)?.[0]);
  transaction(db,()=>{
    approved(ctx,e);
    available(live,n,e);
    insert(db,'INSERT INTO aggregate_agent_drafts VALUES(?,?,?,?,?)',k,kind,id,JSON.stringify(value),hash([binding,value,r]));
  });
  return 'staged';
}
export async function preview(ctx,e) {
  const item=approved(ctx,e);
  const parts=await Promise.all(kinds.map(kind=>verifiedPart(ctx,e,item,kind)));
  const current=approved(ctx,e);
  return combine(ctx,e,current,parts);
}
function combine(ctx,e,item,proofs) {
  const {n,k,binding,channels,decided}=item;
  const parts=kinds.map(kind=>draftPart(ctx,e,item,kind));
  check(hash(parts)===hash(proofs),'Draft changed during lookup');
  const record={key:k,school:schools.get(n.qid).names.en,url:n.url,publishedAt:n.publishedAt,
    fingerprint:n.fingerprint,binding,channels,decided,agent:e.agent,manifest:e.manifest,
    title:parts[0].value,summary:parts[1].value,usage:parts.map(p=>p.usage)};
  return {...record,draft:hash(record)};
}
function verifyStored(live,n,e,p,at) {
  const row=live.prepare(`SELECT n.*,d.summary FROM news n JOIN news_details d ON
    d.qid=n.qid AND d.url=n.url AND d.original=n.title WHERE n.qid=? AND n.url=?`).get(n.qid,n.url);
  check(row?.status==='approved' && row.summary===e.summary &&
    ['qid','url','title','publishedAt','source','language','sourceType'].every(k=>row[k]===n[k]),'Formal content drift');
  for (const kind of kinds) {
    const table=kind==='title'?'news_titles':'news_summaries';
    const rows=live.prepare('SELECT * FROM '+table+' WHERE qid=? AND original=? AND language=?').all(...keyFor(n,e,kind));
    check(rows.length===3 && rows.every(r=>['en',...targets].includes(r.target) && p[kind][r.target]===r[kind] &&
      r.model===(r.target==='en'?'original':model)),'Formal translations changed');
  }
  const receipts=live.prepare('SELECT * FROM aggregate_publications WHERE news_key=? ORDER BY channel').all(p.key);
  check(receipts.length===p.channels.length && receipts.every((r,i)=>r.channel===p.channels[i] &&
    r.released_at===at && r.reviewed_at===p.decided && r.fingerprint===p.fingerprint),'Receipt mismatch');
}
export async function releaseOne(ctx,e,decision) {
  const {db,live}=ctx, item=approved(ctx,e);
  const proofs=await Promise.all(kinds.map(kind=>verifiedPart(ctx,e,item,kind)));
  // Different WAL files cannot share a crash-atomic commit. Freeze the pilot
  // while writing only the formal WAL. A retry verifies all prior rows.
  return transaction(db,()=>transaction(live,()=>{
    const current=approved(ctx,e), {n,k,binding}=current;
    const p=combine(ctx,e,current,proofs);
    const at=sec();
    check(decision?.verdict==='approved' && decision.reviewer===ctx.finalAgent &&
      decision.reviewer!==e.agent && decision.key===k && decision.draft===p.draft &&
      decision.authorization===ctx.authorization && sha(decision.record) &&
      Number.isSafeInteger(decision.reviewed) && decision.reviewed<=at &&
      decision.reviewed>=Math.floor(Math.max(...p.usage.map(r=>r.finished))/1000),'Missing trilingual approval');
    const audit=JSON.stringify({sourceAgent:e.agent,actor:e.actor,sourceReviewer:e.reviewer,manifest:e.manifest,
      sourceDigest:e.sourceDigest,decision});
    const prior=live.prepare('SELECT * FROM aggregate_agent_releases WHERE news_key=?').get(k);
    if (prior) {
      check(prior.binding===binding && prior.draft===p.draft && prior.decision===audit,'Conflicting release');
      verifyStored(live,n,e,p,prior.released);
      return prior.released;
    }
    available(live,n,e);
    const previous=live.prepare('SELECT updatedAt FROM refresh WHERE qid=?').get(n.qid)?.updatedAt??null;
    const stamp=new Date().toISOString();
    insert(live,'INSERT INTO aggregate_agent_releases VALUES(?,?,?,?,?,?)',k,binding,p.draft,audit,at,previous);
    insert(live,"INSERT INTO news(qid,url,title,publishedAt,source,language,sourceType,status) VALUES(?,?,?,?,?,?,?,'approved')",
      n.qid,n.url,n.title,n.publishedAt,n.source,n.language,n.sourceType);
    insert(live,'INSERT INTO news_details(qid,url,original,summary,author,next) VALUES(?,?,?,?,NULL,?)',
      n.qid,n.url,n.title,e.summary,Date.now()+30*86400000);
    for (const kind of kinds) {
      const table=kind==='title'?'news_titles':'news_summaries', fields=keyFor(n,e,kind);
      for (const t of ['en',...targets]) {
        insert(live,'INSERT INTO '+table+' VALUES(?,?,?,?,?,?,?)',...fields,t,p[kind][t],t==='en'?'original':model,stamp);
        if (t!=='en') insert(live,`INSERT INTO translation_results(call,job,language,target,state,reason,candidate)
          VALUES(?,?,?,?,'saved','reviewed',?)`,callId(k,kind),hash([kind,...fields,t]),n.language,t,hash(p[kind][t]));
      }
    }
    insert(live,'INSERT OR REPLACE INTO refresh(qid,updatedAt) VALUES(?,?)',n.qid,stamp);
    for (const channel of p.channels) insert(live,`INSERT INTO aggregate_publications
      (channel,news_key,fingerprint,reviewed_at,released_at) VALUES(?,?,?,?,?)`,channel,k,n.fingerprint,p.decided,at);
    verifyStored(live,n,e,p,at);
    return at;
  }));
}
