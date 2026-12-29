import { randomUUID } from 'node:crypto';
import { schools, reloadRoster } from './discovery/catalog.mjs';
import { model, newsModel, settings, taskFor, readReceipt } from '../../agents/news/model.mjs';
import { fingerprint, promptFor, validate, align } from './translation-policy.mjs';

const schema = new WeakSet();
export function initTranslations(db) {
  if (schema.has(db)) return;
  db.exec("PRAGMA busy_timeout=5000;" +
    "CREATE TABLE IF NOT EXISTS news_retry(qid TEXT,original TEXT,language TEXT,tries INTEGER,next INTEGER,PRIMARY KEY(qid,original,language));" +
    "CREATE TABLE IF NOT EXISTS news_target_retry(qid TEXT,original TEXT,language TEXT,target TEXT,tries INTEGER,next INTEGER,gap INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(qid,original,language,target));" +
    "CREATE TABLE IF NOT EXISTS summary_target_retry(qid TEXT,original TEXT,language TEXT,target TEXT,tries INTEGER,next INTEGER,PRIMARY KEY(qid,original,language,target));" +
    "CREATE TABLE IF NOT EXISTS summary_cursor(id INTEGER PRIMARY KEY,target TEXT);" +
    "INSERT OR IGNORE INTO summary_cursor VALUES(1,'zh');" +
    "CREATE TABLE IF NOT EXISTS translation_calls(id TEXT PRIMARY KEY,kind TEXT,mode TEXT,created INTEGER,finished INTEGER," +
    "started INTEGER DEFAULT 0,sent INTEGER DEFAULT 0,receipt TEXT,input INTEGER,output INTEGER);" +
    "CREATE TABLE IF NOT EXISTS translation_turns(call TEXT PRIMARY KEY,task TEXT NOT NULL);" +
    "CREATE TABLE IF NOT EXISTS translation_pending(call TEXT PRIMARY KEY,jobs TEXT NOT NULL,due INTEGER NOT NULL);" +
    "CREATE INDEX IF NOT EXISTS translation_due ON translation_pending(due);" +
    "CREATE TABLE IF NOT EXISTS translation_results(call TEXT,job TEXT,language TEXT,target TEXT,state TEXT,reason TEXT," +
    "candidate TEXT,PRIMARY KEY(call,job));" +
    "CREATE INDEX IF NOT EXISTS translation_history ON translation_results(job,state);" +
    "CREATE UNIQUE INDEX IF NOT EXISTS translation_one_owner ON translation_results(job) WHERE state IN ('running','preview');");
  schema.add(db);
}

export const jobId = (kind,key,target) => fingerprint([kind,...key,target]);
export function reserved(db,kind,key,target) {
  return !!db.prepare("SELECT 1 FROM translation_results WHERE job=? AND state IN ('running','preview','review') LIMIT 1")
    .get(jobId(kind,key,target));
}

function transaction(db,fn) {
  db.exec('BEGIN IMMEDIATE');
  try { const value=fn(); db.exec('COMMIT'); return value; }
  catch (error) { db.exec('ROLLBACK'); throw error; }
}

export function eligible(db,kind,key,target) {
  if (!schools.has(key[0])) return false;
  const lang = new Intl.Locale(key[2]);
  if (lang.language === target && (target !== 'zh' || lang.maximize().script === 'Hans')) return false;
  const existing = kind==='title'?'news_titles':'news_summaries';
  if (db.prepare('SELECT 1 FROM '+existing+' WHERE qid=? AND original=? AND language=? AND target=?').get(...key,target)) return false;
  const query = kind==='title' ? "SELECT 1 FROM news WHERE status='approved' AND qid=? AND title=? AND language=?" :
    "SELECT 1 FROM news n JOIN news_details d ON n.qid=d.qid AND n.url=d.url AND n.title=d.original " +
    "WHERE n.status='approved' AND n.qid=? AND d.summary=? AND n.language=?";
  return !!db.prepare(query).get(...key);
}

function save(db,kind,key,target,text) {
  const title = kind==='title';
  const table = title?'news_titles':'news_summaries';
  db.prepare('INSERT INTO '+table+' VALUES(?,?,?,?,?,?,?)').run(...key,target,text,model,new Date().toISOString());
  db.prepare('DELETE FROM '+(title?'news_target_retry':'summary_target_retry')+
    ' WHERE qid=? AND original=? AND language=? AND target=?').run(...key,target);
  if (title) db.prepare('DELETE FROM news_retry WHERE qid=? AND original=? AND language=?').run(...key);
}

function sourceRevision(db,kind,key) {
  const query = kind==='title'
    ? "SELECT url,title,publishedAt,source,sourceType FROM news WHERE status='approved' AND qid=? AND title=? AND language=? ORDER BY url"
    : "SELECT n.url,n.title,n.publishedAt,n.source,n.sourceType FROM news n JOIN news_details d " +
      "ON n.qid=d.qid AND n.url=d.url AND n.title=d.original WHERE n.status='approved' AND n.qid=? AND d.summary=? AND n.language=? ORDER BY n.url";
  return fingerprint([key,schools.get(key[0])?.names.en,db.prepare(query).all(...key)]);
}

function legacy(db,kind,{job,key,target}) {
  const prior=db.prepare(`SELECT r.call,r.state,c.receipt FROM translation_results r LEFT JOIN translation_calls c
    ON c.id=r.call LEFT JOIN translation_turns t ON t.call=r.call
    WHERE r.job=? AND (t.task IS NULL OR c.id IS NULL OR c.started OR c.sent OR c.receipt IS NOT NULL
    OR r.state!='skipped') LIMIT 1`).get(job);
  if (prior) return prior;
  const table=kind==='title'?'news_target_retry':'summary_target_retry';
  return db.prepare('SELECT tries FROM '+table+' WHERE qid=? AND original=? AND language=? AND target=?').get(...key,target)
    || (kind==='title' && db.prepare('SELECT tries FROM news_retry WHERE qid=? AND original=? AND language=?').get(...key));
}

export async function translateBatch(db,kind,jobs,infer=newsModel(),now=Date.now(),mode='auto',hint='') {
  initTranslations(db);
  reloadRoster();
  if (!['title','summary'].includes(kind) || !['auto','recover'].includes(mode) ||
      !jobs.length || jobs.length>(kind==='title'?4:3)) throw Error('Invalid batch');
  const qid=jobs[0].key[0];
  const targets=jobs.flatMap(({key,targets},index)=>targets.map(target=>({
    key,target,index,job:jobId(kind,key,target),
  })));
  if (!targets.length || targets.some(t=>t.key[0]!==qid || !['en','ja','zh'].includes(t.target)))
    throw Error('Invalid translation target');
  const id=randomUUID();
  const revisions=jobs.map(({key})=>sourceRevision(db,kind,key));
  const prompt=promptFor(kind,jobs,schools.get(qid).names.en);
  const context={
    locale:[...new Set(targets.map(t=>t.target))].sort().join(','),
    revision:fingerprint(revisions), evidence:fingerprint(targets.map(t=>t.job)),
    check() {
      reloadRoster();
      if (targets.some(t=>!eligible(db,kind,t.key,t.target) || revisions[t.index]!==sourceRevision(db,kind,t.key)))
        throw Object.assign(Error('Stale translation'),{category:'stale'});
    },
  };
  const task=fingerprint(taskFor(kind,qid,context));
  const prior=transaction(db,()=>{
    context.check();
    const old=targets.map(t=>legacy(db,kind,t)).find(Boolean);
    if (old) return old;
    db.prepare('INSERT INTO translation_calls(id,kind,mode,created) VALUES(?,?,?,?)').run(id,kind,mode,now);
    db.prepare('INSERT INTO translation_turns VALUES(?,?)').run(id,task);
    db.prepare('INSERT INTO translation_pending VALUES(?,?,?)').run(id,JSON.stringify(jobs),now+60000);
    for (const {job,key,target} of targets) {
      db.prepare("INSERT INTO translation_results(call,job,language,target,state,candidate) VALUES(?,?,?,?,'running',?)")
        .run(id,job,key[2],target,sourceRevision(db,kind,key));
    }
  });
  if (prior) {
    if (mode==='recover') throw Error('Prior translation requires reconciliation');
    transaction(db,()=>{
      db.prepare('INSERT INTO translation_calls(id,kind,mode,created,finished) VALUES(?,?,?,?,?)').run(id,kind,mode,now,now);
      for (const t of targets) {
        if (legacy(db,kind,t)) db.prepare("INSERT INTO translation_results(call,job,language,target,state,reason) VALUES(?,?,?,?,'review','legacy')")
          .run(id,t.job,t.key[2],t.target);
      }
    });
    return 'deferred';
  }
  const usage=event=>{
    db.prepare(`UPDATE translation_calls SET started=max(started,?),sent=max(sent,?),receipt=coalesce(?,receipt),
      input=coalesce(?,input),output=coalesce(?,output) WHERE id=?`)
      .run(+!!event.started,+!!event.sent,event.receipt??null,event.input??null,event.output??null,id);
  };
  let response;
  try {
    response=await infer(hint ? hint+'\n'+prompt : prompt,kind,usage,qid,context);
    if (response?.model!==model || (response.key && response.key!==task)) throw Error('Unapproved model');
  } catch (error) {
    const reason=['model-backoff','model-lease','dispatch-disabled','stale','awaiting-settlement'].includes(error.category)
      ? error.category : 'execution_unknown';
    transaction(db,()=>{
      db.prepare('UPDATE translation_calls SET finished=? WHERE id=?').run(Date.now(),id);
      const sent=db.prepare('SELECT sent FROM translation_calls WHERE id=?').get(id).sent;
      if (reason!=='awaiting-settlement') db.prepare('DELETE FROM translation_pending WHERE call=?').run(id);
      const held=sent || ['execution_unknown','awaiting-settlement'].includes(reason);
      db.prepare('UPDATE translation_results SET state=?,reason=? WHERE call=?').run(held?'review':'skipped',reason,id);
    });
    throw error;
  }
  return finish(db,id,kind,jobs,mode,response);
}

function finish(db,id,kind,jobs,mode,response) {
  reloadRoster();
  const values=align(jobs,response.value);
  return transaction(db,()=>{
    const previews=[];
    let saved=0;
    db.prepare(`UPDATE translation_calls SET finished=coalesce(finished,?),receipt=coalesce(receipt,?),
      input=coalesce(input,?),output=coalesce(output,?) WHERE id=?`)
      .run(Date.now(),response.receipt??null,response.usage?.input??null,response.usage?.output??null,id);
    for (const [index,{key,targets}] of jobs.entries()) for (const target of targets) {
      const job=jobId(kind,key,target);
      const row=db.prepare('SELECT * FROM translation_results WHERE call=? AND job=?').get(id,job);
      if (row?.state==='preview' && mode==='recover') {
        const result=values && validate(kind,key,target,values[index][target]);
        if (result?.text && eligible(db,kind,key,target) &&
            fingerprint([sourceRevision(db,kind,key),result.text])===row.candidate)
          previews.push({call:id,job,text:result.text});
        continue;
      }
      if (!row || !['running','review'].includes(row.state)) continue;
      let state='review', reason, candidate=row.candidate;
      if (!eligible(db,kind,key,target) || row.candidate!==sourceRevision(db,kind,key)) {
        reason='stale';
      } else {
        const result=values ? validate(kind,key,target,values[index][target]) : {reason:'alignment'};
        if (result.reason) {
          reason=result.reason;
        } else if (mode==='recover') {
          state='preview'; reason='pending-review'; candidate=fingerprint([candidate,result.text]);
          previews.push({call:id,job,text:result.text});
        } else {
          save(db,kind,key,target,result.text);
          state='saved'; reason='ok'; saved++;
        }
      }
      db.prepare("UPDATE translation_results SET state=?,reason=?,candidate=? WHERE call=? AND job=?")
        .run(state,reason,candidate,id,job);
    }
    if (mode!=='recover') db.prepare('DELETE FROM translation_pending WHERE call=?').run(id);
    return mode==='recover'?previews:saved?'saved':'deferred';
  });
}

export async function resumeTranslation(db,id,jobs,options=settings()) {
  reloadRoster();
  const row=db.prepare('SELECT kind,mode,task FROM translation_calls JOIN translation_turns ON id=call WHERE id=?').get(id);
  if (!row) throw Error('Unknown translation');
  const {kind,mode,task}=row;
  if (!jobs) jobs=JSON.parse(db.prepare('SELECT jobs FROM translation_pending WHERE call=?').get(id).jobs);
  const expected=taskFor(kind,jobs[0].key[0],{
    locale:[...new Set(jobs.flatMap(j=>j.targets))].sort().join(','),
    revision:fingerprint(jobs.map(({key})=>sourceRevision(db,kind,key))),
    evidence:fingerprint(jobs.flatMap(({key,targets})=>targets.map(t=>jobId(kind,key,t)))),
  });
  if (fingerprint(expected)!==task) throw Object.assign(Error('Translation changed'),{category:'stale'});
  const response=await readReceipt(task,options);
  return finish(db,id,kind,jobs,mode,response);
}

// Lease only a lookup, never another model call. Manual previews remain operator-owned.
export async function resumeQueued(db,options=settings(),now=Date.now()) {
  const row=transaction(db,()=>{
    const pending=db.prepare(`SELECT p.call FROM translation_pending p JOIN translation_calls c ON p.call=c.id
      WHERE p.due<=? AND c.mode='auto' AND c.finished IS NOT NULL AND EXISTS (
        SELECT 1 FROM translation_results r WHERE r.call=p.call AND r.state='review'
          AND r.reason IN ('awaiting-settlement','interrupted'))
      ORDER BY p.due LIMIT 1`).get(now);
    if (pending) db.prepare('UPDATE translation_pending SET due=? WHERE call=?').run(now+300000,pending.call);
    return pending;
  });
  if (!row) return 'idle';
  try {
    return await resumeTranslation(db,row.call,null,options);
  } catch (error) {
    if (error.category==='awaiting-settlement') return 'deferred';
    if (['stale','execution_unknown'].includes(error.category)) {
      db.prepare("UPDATE translation_results SET reason=? WHERE call=? AND state='review'").run(error.category,row.call);
      return 'deferred';
    }
    throw error;
  }
}

// Only a previously validated, reviewed candidate can pass. Recheck the
// approved live text, roster and destination while holding the writer lock.
export async function approvePreview(db,kind,key,target,preview,{omitHonorifics=false,options=settings()}={}) {
  const job=jobId(kind,key,target);
  const proof=db.prepare(`SELECT t.task,c.receipt FROM translation_turns t JOIN translation_calls c ON t.call=c.id
    JOIN translation_results r ON r.call=t.call WHERE r.call=? AND r.job=? AND r.state='preview' AND c.mode='recover'`)
    .get(preview.call,job);
  if (!proof || preview.job!==job || (await readReceipt(proof.task,options)).receipt!==proof.receipt)
    throw Error('Unconfirmed preview');
  reloadRoster();
  return transaction(db,()=>{
    const row=db.prepare("SELECT candidate FROM translation_results WHERE call=? AND job=? AND state='preview'").get(preview.call,job);
    if (!row || fingerprint([sourceRevision(db,kind,key),preview.text])!==row.candidate || !eligible(db,kind,key,target))
      throw Error('Stale or unverified preview');
    let text = preview.text;
    if (omitHonorifics && validate(kind,key,target,text).reason==='gendered-honorific')
      text = text.replace(/先生|女士/g,'');
    if (validate(kind,key,target,text).text!==text) throw Error('Invalid reviewed text');
    save(db,kind,key,target,text);
    db.prepare("UPDATE translation_results SET state='saved',reason=? WHERE call=? AND job=?")
      .run(text===preview.text?'reviewed':'reviewed-neutral',preview.call,job);
    db.prepare("UPDATE translation_results SET state='resolved' WHERE job=? AND state='review'").run(job);
  });
}

export function recoverInterrupted(db) {
  initTranslations(db);
  transaction(db,()=>{
    db.exec(`UPDATE translation_results SET state='skipped',reason='before-send'
      WHERE state='running' AND call IN (SELECT id FROM translation_calls JOIN translation_turns ON id=call
        WHERE mode='auto' AND started=0 AND sent=0 AND receipt IS NULL);
      UPDATE translation_results SET state='review',reason='interrupted' WHERE state='running';`);
    db.exec("DELETE FROM translation_pending WHERE call IN (SELECT call FROM translation_results WHERE reason='before-send')");
    db.prepare("UPDATE translation_calls SET finished=? WHERE finished IS NULL AND mode IN ('auto','recover')").run(Date.now());
  });
}
