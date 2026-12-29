// Private local terminal only. This command never opens the live news store.
import {DatabaseSync} from 'node:sqlite';
import {lstatSync} from 'node:fs';
import {join} from 'node:path';
import {createInterface} from 'node:readline/promises';
import {decide} from './publication.mjs';
import {publishedIds} from './published.mjs';
import {schools, release} from '../discovery/catalog.mjs';

process.umask(0o077);
const local=name=>join(process.env.NEWS_AGGREGATE_ROOT,name);
const path=local('state/pilot.sqlite');
if (process.env.NEWS_ROSTER!==local('published.json')) throw Error('Expected the active aggregate roster');
publishedIds(release,schools);
for (const name of [local(''),local('state'),path,local('published.json')]) {
  const info=lstatSync(name);
  if (info.isSymbolicLink() || info.uid!==process.getuid() || (info.mode&0o077))
    throw Error('Private operator access required');
}
const [command='status',arg,extra]=process.argv.slice(2);
const key=/^[a-f0-9]{64}$/.test(arg||'');
const page=/^[1-9]\d{0,5}$/.test(arg??'1');
if (extra!==undefined || !(command==='status' && arg===undefined ||
    ['list','legacy'].includes(command) && page || ['show','decide'].includes(command) && key))
  throw Error('Usage: status | list [page] | legacy [page] | show KEY | decide KEY');
const db=new DatabaseSync(path,{readOnly:true});
const show=data=>console.log(JSON.stringify(data).replace(/[\u007f-\u009f\u202a-\u202e\u2066-\u2069]/gu,''));
const pending=`FROM news n LEFT JOIN aggregate_items i USING(qid,url) WHERE n.status='pending'`;
let item;
try {
  db.exec('PRAGMA busy_timeout=3000; PRAGMA query_only=ON; BEGIN');
  if (command==='status') {
    show(db.prepare(`SELECT count(*) pending,count(i.news_key) linked,
      count(*)-count(i.news_key) legacy,(SELECT count(*) FROM aggregate_reviews) decisions,
      (SELECT count(*) FROM aggregate_review_audit) audit ${pending}`).get());
  } else if (['list','legacy'].includes(command)) {
    const rows=db.prepare(`SELECT n.qid,n.title,n.url,n.publishedAt,n.source,n.language,i.news_key,i.admitted_at
      ${pending} AND i.news_key IS ${command==='legacy'?'':'NOT'} NULL
      ORDER BY i.admitted_at,n.qid,n.url LIMIT 20 OFFSET ?`).all((Number(arg??1)-1)*20);
    show({page:Number(arg??1),count:rows.length,readOnly:command==='legacy'});
    for (const row of rows) show({...row,school:schools.get(row.qid)?.names.en});
  } else {
    item=db.prepare(`SELECT n.*,i.news_key,i.fingerprint,i.admitted_at,r.verdict,r.reviewed_at
      FROM aggregate_items i JOIN news n USING(qid,url) LEFT JOIN aggregate_reviews r USING(news_key)
      WHERE i.news_key=?`).get(arg);
    if (!item || !schools.has(item.qid)) throw Error('No linked item on the active roster');
    const links=db.prepare(`SELECT l.day,l.provider,l.owner,l.linked_at,c.result,c.reason
      FROM aggregate_links l JOIN candidates c USING(day,provider,qid,n)
      WHERE l.news_key=? AND l.qid=? AND l.linked_at=c.at`).all(arg,item.qid);
    show({...item,school:schools.get(item.qid).names.en,links});
  }
} finally {db.close();}
if (command==='decide') {
  if (!process.stdin.isTTY || !process.stdout.isTTY) throw Error('Interactive terminal required');
  if (item.status!=='pending') throw Error('Decision already recorded');
  const terminal=createInterface({input:process.stdin,output:process.stdout});
  try {
    const who=(await terminal.question('审核人姓名或个人工号（记录至内部审计表） ')).trim();
    const answer=await terminal.question('核实院校、原文、标题和时间后输入 approved 或 rejected，其他输入取消。审批与发布分开。 ');
    if (!['approved','rejected'].includes(answer) ||
        await terminal.question('请重新输入完整新闻键确认单条决定 ')!==arg) throw Error('Cancelled');
    const writer=new DatabaseSync(path);
    try {
      writer.exec('PRAGMA busy_timeout=5000');
      decide(writer,arg,answer,undefined,who);
      show({verdict:answer,news_key:arg});
    } finally {writer.close();}
  } finally {terminal.close();}
}
