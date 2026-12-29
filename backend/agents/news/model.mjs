import { randomUUID } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { dirname, isAbsolute, join } from 'node:path';
import { runModel } from '../../harness/client.mjs';
import { fingerprint } from '../../pipelines/news/translation-policy.mjs';

export const model = 'newapi/qwen4-35b-a3b';

function fault(category, message = category) {
  return Object.assign(Error(message), {category});
}

export function taskFor(kind, qid, {locale, revision, evidence}) {
  if (!/^Q[1-9]\d*$/.test(qid) || !['discovery','title','summary','aggregate-title','aggregate-summary'].includes(kind))
    throw fault('invalid-task');
  return {domain:'news', evidence, kind, locale, revision, subject:qid};
}

export function settings() {
  return {
    python: process.env.UNIRANK_HARNESS_PYTHON,
    root: process.env.UNIRANK_HARNESS_ROOT,
    live: process.env.UNIRANK_HARNESS_LIVE === '1',
    dbPath: process.env.NEWS_DB,
    pool: process.env.UNIRANK_POOL,
  };
}

export function requireDispatch(options = settings()) {
  if (!options.live && !options.loopback) throw fault('dispatch-disabled');
  if (options.live && (!isAbsolute(process.env.UNIRANK_MODEL_INDEX || '') ||
      !process.env.UNIRANK_MODEL_INDEX_ID?.trim() || !options.pool ||
      !options.root || !options.python || !options.dbPath)) throw fault('gateway-config');
}

export function claimSlot(db, kind, now = Date.now()) {
  db.exec('PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS slots (token TEXT PRIMARY KEY, kind TEXT, expires INTEGER); BEGIN IMMEDIATE');
  try {
    db.prepare('DELETE FROM slots WHERE expires<=?').run(now);
    const token = randomUUID();
    const result = db.prepare('INSERT INTO slots SELECT ?,?,? WHERE (SELECT count(*) FROM slots)<8')
      .run(token,kind,now+660000);
    db.exec('COMMIT');
    return result.changes ? token : null;
  } catch (error) {
    db.exec('ROLLBACK');
    throw error;
  }
}

const schema = {
  type:'object', required:['picks'], additionalProperties:false,
  properties:{picks:{type:'array',maxItems:3,items:{
    type:'object',required:['id','kind'],additionalProperties:false,
    properties:{id:{type:'integer'},kind:{type:'string'}},
  }}},
};

export function newsModel(options = settings()) {
  return async function infer(prompt, kind, observe, qid, context) {
    if (typeof prompt !== 'string' || !prompt.trim() || prompt.length > 8000) throw fault('invalid-prompt');
    const task = taskFor(context.aggregate ? 'aggregate-'+kind : kind, qid, context);
    const key = fingerprint(task);
    const {reference,lookupOnly} = context.bind?.(key) || {};
    if (reference) {
      await runModel({task,reference}, {...options,action:'block'});
      throw fault('execution_unknown');
    }
    if (lookupOnly) return readReceipt(key,options);
    requireDispatch(options);
    const request = {task,prompt,stream:true,schema:kind==='discovery'?schema:{type:'object'}};
    let receipt = await runModel({key}, {...options,action:'lookup'});
    if (!receipt) {
      receipt = await dispatch(options, request, observe, context);
    }
    return checked(receipt,key,options,observe);
  };
}

export async function readReceipt(key,options) {
  const receipt=await runModel({key},{...options,action:'lookup'});
  if (!receipt) throw fault('execution_unknown');
  return checked(receipt,key,options);
}

function checked(receipt,key,options,observe) {
  if (receipt.key!==key || receipt.simulated!==Boolean(options.loopback)) throw fault('execution_unknown');
  const [usage] = receipt.requests;
  if (usage && !receipt.reused && observe) {
    const {input,output,cache,reasoning} = usage.tokens;
    observe({receipt:usage.id_sha256, input:input+cache.read+cache.write, output:output+reasoning});
  }
  if (receipt.state!=='completed' || receipt.settled!==true || receipt.requestIds.length!==1 ||
      receipt.requests.length!==1 || usage.id_sha256!==receipt.requestIds[0])
    throw fault(receipt.state==='completed'?'awaiting-settlement':'execution_unknown');
  return {model, value:receipt.result, key, receipt:usage.id_sha256, usage:receipt.usage, reused:receipt.reused};
}

async function dispatch(options, request, observe, context) {
  const db = new DatabaseSync(options.dbPath);
  let pool;
  try {
    db.exec('PRAGMA busy_timeout=5000; CREATE TABLE IF NOT EXISTS news_local_inference (' +
      'id INTEGER PRIMARY KEY, next INTEGER, failures INTEGER);' +
      'INSERT OR IGNORE INTO news_local_inference VALUES(1,0,0)');
    const { next } = db.prepare('SELECT next FROM news_local_inference WHERE id=1').get();
    if (next > Date.now()) throw Object.assign(fault('model-backoff','Cooldown'), {retryAfterMs: next-Date.now()});
    pool = new DatabaseSync(options.pool || join(dirname(options.dbPath),'inference.sqlite'));
    const token = claimSlot(pool,request.task.kind);
    if (!token) throw Object.assign(fault('model-lease','Cooldown'), {retryAfterMs:400});
    try {
      context.check?.();
      observe({started:true,sent:true});
      const response = await runModel(request,options);
      if (response.state==='completed') {
        db.prepare('UPDATE news_local_inference SET failures=0 WHERE id=1 AND next<=? AND failures>0').run(Date.now());
      } else if (response.state==='execution_unknown' || response.reason?.startsWith('gateway.')) {
        throw fault('execution_unknown');
      }
      return response;
    } catch (error) {
      if (error.category!=='stale') {
        const now = Date.now();
        db.prepare('UPDATE news_local_inference SET next=?+min(900000,15000*(1 << min(failures,6))), failures=failures+1 WHERE id=1 AND next<=?').run(now,now);
      }
      throw error;
    } finally {
      pool.prepare('DELETE FROM slots WHERE token=?').run(token);
    }
  } finally {
    pool?.close();
    db.close();
  }
}
