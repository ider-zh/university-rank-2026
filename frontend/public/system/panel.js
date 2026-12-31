'use strict';
const select = document.querySelector('select');
const indicator = document.querySelector('#indicator');
const main = document.querySelector('main');
const t = s => s.split('|')[Number(select.value)] ?? s;
const number = v => Number.isSafeInteger(v) && v >= 0;
const fmt = n => number(n) ? n.toLocaleString('en-US') : t('缺失|Missing|欠損');
const date = n => number(n) && n<253402271999
  ? new Date((n+28800)*1000).toISOString().slice(0,19).replace('T',' ')
  : t('缺失|Missing|欠損');
const pair = (label,value) => '<span><small>'+t(label)+'</small><b>'+value+'</b></span>';
const row = (a,b) => '<div class="row">'+a+b+'</div>';
const states = {ok:'正常|Current|正常',pending:'未接入|Not connected|未接続',
  stale:'已过期|Stale|期限切れ',partial:'缺少心跳|No heartbeat|心拍未受信',
  down:'已停止|Stopped|停止',missing:'数据缺失|Unavailable|データ欠損'};
const badge = (x,label) => '<span class="badge '+(x.state==='ok'?'':x.state==='down'?'bad':'warn')+'">'+
  t(label || states[x.state] || states.missing)+'</span>';
const heading = (label,x) => row('<h3>'+t(label)+'</h3>',badge(x));
const start = x => number(x.start) ? '<p>'+t('统计起点|Since|集計開始')+' '+date(x.start)+'</p>' : '';
const latest = x => number(x.last) ? '<p>'+t('最后成功|Last success|最終成功')+' '+date(x.last)+'</p>' : '';
const foot = s => '<div class="foot">'+s+'</div>';
const rate = x => x.tasks>0 && number(x.ok) ? (100*x.ok/x.tasks).toFixed(1)+'%' : t('暂无任务|No tasks|タスクなし');
const labels = {
  alumni:'校友展示|Alumni showcase|卒業生紹介',
  'alumni-storage':'校友图片存储|Alumni image storage|卒業生の画像保存',
  'news-aggregate':'在榜高校新闻候选|News candidates from ranked universities|掲載大学のニュース候補',
  news:'已审核新闻|Approved news|承認済みニュース',photos:'校园图片评审|Campus photo reviews|キャンパス画像審査',
  catalog:'院校数据批次|University dataset|大学データ',model:'共享网关 · Qwen4 35B|Shared gateway · Qwen4 35B|共有ゲートウェイ · Qwen4 35B',
  wiki:'百科抽取 · 候选产出|Encyclopedia · candidates|百科事典抽出 · 候補',
  pipeline:'院校数据处理|University processing|大学データ処理',gaokao:'高考录取线|Gaokao cutoffs|中国大学入試合格ライン',
  translation:'新闻翻译|News translation|ニュース翻訳',discovery:'新闻源巡检|Feed checks|配信元の確認',
  collector:'新闻采集服务|News collection|ニュース収集',translator:'翻译服务|Translation|翻訳',
  api:'新闻接口|News API|ニュース配信',slots:'本地推理任务|Local inference|ローカル推論'
};
const title = '系统状态|System status|システム状況';
const added='今日新增|Added today|本日追加', updated='今日更新|Updated today|本日更新';
const pending='积压|Queued|待機中', success='成功率|Success rate|成功率';
const agentKeys=['wiki','pipeline','gaokao'];
let snapshot,loadedAt=0,loadState='loading',refreshFailed=false,isRefreshing=false;

function graph(x) {
  const hours=[];
  for(let i=23;i>=0;i--) if(number(x['h'+i])) hours.push([date(x.at-i*3600).slice(11,13),x['h'+i]]);
  if(!hours.length) return badge(x);
  const max=Math.max(1,...hours.map(v=>v[1]));
  const message=([hour,value])=>hour+':00 · '+fmt(value)+' Token';
  return row('<h3>'+t('每小时用量 · 近 24 小时|Hourly usage · last 24 h|時間別使用量 · 過去24時間')+'</h3>',
    '<span class="chartInfo">'+message(hours.at(-1))+'</span>')+
    '<div class="chart">'+hours.map(item=>{
      const h=Math.max(1,item[1]*132/max);
      return '<div class="bar" tabindex="0" aria-label="'+message(item)+'"><svg viewBox="0 0 30 140" preserveAspectRatio="none" aria-hidden="true"><rect y="'+(140-h)+'" height="'+h+'" width="30" rx="2"/></svg></div>';
    }).join('')+'</div><div class="axis">'+hours.map(([h])=>'<span>'+h+'</span>').join('')+'</div>'+
    '<small>'+t('按整点分组，当前小时统计至最近采样|Clock hours through the latest sample|現在時刻の集計は直近の観測まで')+'</small>';
}

function content(key,x) {
  let body='';
  if(x.state==='ok'){
    if(key==='catalog'){
      body='<div class="split">'+pair('院校（所）|Universities|大学数',fmt(x.schools))+
        pair('事实字段（项）|Facts|事実項目',fmt(x.facts))+'</div><p>'+
        t('2025-12-01 批次 · 建校年、学生数、教师数、类型、学科方向及捐赠基金六类有值字段|2025-12-01 batch · populated fields for founding year, students, faculty, type, academic focus and endowment|2025-12-01 版 · 創立年、学生数、教員数、種別、専門分野、基金の有効な項目')+'</p>';
    }else{
      body='<strong>'+fmt(x.total)+'</strong><small>'+t(key==='photos'?'评审图片总数（张）|Distinct images reviewed|審査済み画像数':'新闻总数（条）|Total articles|記事総数')+
        '</small><div class="split">'+pair(added,fmt(x.added))+pair(updated,fmt(x.updated))+'</div>'+start(x);
    }
  }
  return '<section class="card">'+heading(labels[key],x)+body+(x.last?foot(latest(x)):'')+'</section>';
}

function agent(key,x){
  const items=[];
  for(const [k,label] of [['active','执行中|Running|実行中'],['backlog',pending],['tasks','今日完成|Finished today|本日完了']])
    if(number(x[k]))items.push(pair(label,fmt(x[k])));
  if(number(x.tasks)){
    items.push(pair(success,rate(x)),pair('失败|Failed|失敗',fmt(x.tasks-x.ok)));
  }
  for(const [k,label] of [['tokens','今日 Token|Tokens today|本日 Token'],['added',added],['updated',updated]])
    if(number(x[k]))items.push(pair(label,fmt(x[k])));
  return '<section class="card agent">'+heading(labels[key],x)+(items.length?'<div class="split">'+items.join('')+'</div>':'')+
    (x.heartbeat?'<p>'+t('最后心跳|Heartbeat|最終心拍')+' '+date(x.heartbeat)+'</p>':'')+
    latest(x)+start(x)+'</section>';
}

const flowNames={
  alumni:labels.alumni,
  ranking:'Wikipedia 排名参数|Wikipedia ranking data|Wikipedia ランキング指標',
  research:'Research Agent 工作流|Research Agent Workflow|リサーチエージェントのワークフロー',
  refresh:'Wikipedia 增量|Wikipedia updates|Wikipedia 差分更新',
  profile:'三语简介与信息框|Profiles & infoboxes|3言語の紹介と情報欄',
  campus:'校园相册|Campus photos|キャンパス写真',
  discovery:'新闻源发现|News source discovery|ニュース配信元の探索',
  translation:'新闻三语翻译|News translation|ニュース翻訳',
  website:'官网与多源采集|Website collection|公式サイト収集'
};
const flowState={...states,waiting:'等待输入|Awaiting input|入力待ち',backoff:'等待重试|Retry wait|再試行待ち',running:'运行中|Running|実行中',queued:'排队中|Queued|待機中',
  quarantined:'待核验|Needs verification|確認待ち',deferred:'延后重试|Deferred|再試行待ち',interrupted:'已中断|Interrupted|中断',
  attention:'待处理|Review|要確認',idle:'空闲|Idle|待機',complete:'已结束|Finished|終了',
  stopped:states.down,unconnected:states.pending,done:'已完成|Done|完了',failed:'失败|Failed|失敗',blocked:'阻塞|Blocked|保留'};
const requestedFlow=location.hash.slice(1);
let chosen=Object.hasOwn(flowNames,requestedFlow)?requestedFlow:'research';
const safe=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const value=x=>number(x)?fmt(x):'—';
const scopeNumber=(label,n,detail)=>'<div><small>'+t(label)+'</small><b>'+value(n)+'</b><span>'+detail+'</span></div>';
function cohortsView(c){
  if(c?.state!=='ok'||![c.universe,c.seeds,c.published,c.excluded,c.held,c.withSite,c.refresh].every(number))return '';
  return '<section class="cohorts" aria-label="'+t('高校名单|University rosters|大学リスト')+'">'+
    scopeNumber('高校候选全集|University candidates|候補大学',c.universe,
      t('排除 |Excluded |除外 ')+fmt(c.excluded)+' · '+t('暂缓 |Held |保留 ')+fmt(c.held))+
    scopeNumber('高校采集种子|Collection seeds|収集対象校',c.seeds,
      t('有百科站点 |With Wikipedia pages |Wikipedia 掲載 ')+fmt(c.withSite))+
    scopeNumber('已发布入榜高校|Published universities|掲載大学',c.published,
      t('百科增量范围 |Update scope |差分更新対象 ')+fmt(c.refresh))+'</section>';
}
function taskName(job){
  const name=job.school?.[select.value==='0'?'zh':'en'];
  return [safe(name || (job.seq?'#'+value(job.seq):'')),number(job.year)?String(job.year):'',
    job.kind?t(job.kind==='title'?'标题|Title|見出し':'摘要|Summary|要約'):'',
    ['en','zh','ja'].includes(job.target)?job.target.toUpperCase():'',
    number(job.retryAt)?t('重试|Retry|再試行')+' × '+value(job.retries)+' · '+date(job.retryAt).slice(5,16):'',
    number(job.photos)?value(job.photos)+t(' 张候选| candidates| 枚の候補'):''].filter(Boolean).join(' · ')||'—';
}
const known=(f,key,label)=>number(f[key])?pair(label,fmt(f[key])):'';
const readouts=(items)=>items?'<div class="readouts">'+items+'</div>':'';
const heading4=label=>'<h4>'+t(label)+'</h4>';
const instant=(label,n)=>number(n)?row('<small>'+t(label)+'</small>','<time>'+date(n)+'</time>'):'';
function progressLine(f,label){
  if(!number(f.total)||!number(f.completed)||!f.total||f.completed>f.total)return '';
  return '<div class="countline"><span>'+t(label)+'</span><b>'+fmt(f.completed)+' <small>/ '+fmt(f.total)+'</small></b></div>'+
    '<progress value="'+f.completed+'" max="'+f.total+'" aria-label="'+t(label)+'"></progress>';
}
function taskLists(f){
  const list=(k,label)=>!Array.isArray(f[k])||!f[k].length?'':heading4(label)+f[k].slice(0,3).map(j=>
    row('<b>'+taskName(j)+'</b>','<small>'+(number(j.at)&&k==='recent'?date(j.at).slice(5,16)+' · ':'')+
      t(flowState[j.result]||states.missing)+'</small>')).join('');
  return list('current','正在处理|In progress|処理中')+list('recent','最近结束|Latest results|直近の結果')+
    list('queued','接下来|Up next|次の処理');
}
// The archived school-year pilot and the seed-based metric batch use distinct units.
function currentResearch(f){
  const r=f?.rankingResearch;
  if(!r||!['attention','idle'].includes(r.state)||r.schools!==20||r.metrics!==20||r.total!==400)return null;
  const fields='schools metrics total completed submitted noData failed waiting blocked pending active unresolved completeSchools partialSchools unresolvedSchools pendingSchools schoolNotFound metricNotFound periodNotFound scopeNotFound candidates held leads approved revoked inReview events recovered searchIssues readIssues parseIssues runtimeIssues gatewayIssues requests verified tokens modelSchools directInputs webSteps progressAt baselineRetained baselineMissing scoreRows scoreChanges rankChanges'.split(' ');
  if(!fields.every(k=>number(r[k]))||r.completed!==r.submitted+r.noData||
     r.total!==r.completed+r.failed+r.waiting+r.blocked+r.active+r.pending+r.unresolved||
     r.noData!==r.schoolNotFound+r.metricNotFound+r.scopeNotFound+r.periodNotFound||
     r.submitted!==r.candidates+r.inReview||r.requests!==r.verified||
     r.schools!==r.completeSchools+r.partialSchools+r.unresolvedSchools+r.pendingSchools||
     r.events!==r.recovered+r.searchIssues+r.readIssues+r.parseIssues+r.runtimeIssues+r.gatewayIssues||
     r.baselineRetained+r.baselineMissing!==3*r.schools)return null;
  const sum=items=>items.reduce((a,b)=>a+b,0);
  for(const [key,limit] of [['hours',r.completed],['requestHours',r.requests],['tokenHours',r.tokens]]){
    if(!Array.isArray(r[key])||r[key].length!==24||!r[key].every(number)||sum(r[key])>limit)return null;
  }
  return {...r,at:f.at,backlog:r.pending,tokens:sum(r.tokenHours),
    allTokens:r.tokens,calls:sum(r.requestHours),archive:number(f.total)?f:null};
}
function rankingPanel(r){
  const stat=(label,n)=>row('<span>'+t(label)+'</span>','<b>'+value(n)+'</b>');
  const list=(id,label,total,body)=>'<details data-list="rank-'+id+'"><summary>'+t(label)+
    (number(total)?'<b>'+value(total)+'</b>':'')+'</summary>'+body+'</details>';
  const share=(100*r.completed/r.total).toFixed(1).replace(/\.0$/,'')+'%';
  const intro='<p class="context">'+t('高校采集种子前 |First |収集対象の先頭 ')+fmt(r.schools)+
    t(' 所 × | seeds × | 校 × ')+fmt(r.metrics)+t(' 个指标| metrics| 指標')+'</p>';
  const bar=progressLine(r,t('有效完成|Completed|完了')+' · '+share);
  const signals='<div class="metricSplit">'+
    pair('已提交|Submitted|提出済み',value(r.submitted))+
    pair('查无数据|Not found|該当なし',value(r.noData))+
    pair('待处理|Open|未完了',value(r.total-r.completed))+'</div>';
  const subtitle='<p class="batchNote">'+t('查无数据计入完成，排名沿用已有合格值。|A verified absence counts as complete. Eligible existing values stay in use.|該当なしは完了に含め、ランキングには既存の適格な値を使います。')+'</p>';
  const states=readouts(known(r,'failed','执行失败|Failed|失敗')+known(r,'waiting','可重试|Retry eligible|再試行可能')+
    known(r,'blocked','阻塞|Blocked|保留')+known(r,'unresolved','待对账|Unreconciled|照合待ち'))+
    ((r.pending||r.active)?readouts(known(r,'pending','待执行|Pending|未実行')+known(r,'active','执行中|Running|処理中')):'');
  const school=list('schools','高校进度|University progress|大学別の進捗',r.schools,
    stat('全部完成|Complete|全件完了',r.completeSchools)+stat('部分完成|Partial|一部完了',r.partialSchools)+
    stat('待处理|Unresolved|要対応',r.unresolvedSchools)+stat('尚未完成首项|Awaiting first result|最初の結果待ち',r.pendingSchools));
  const absent=list('missing','查无数据明细 · 指标|Not found · metrics|該当なしの内訳・指標',r.noData,
    stat('未找到高校|University not found|大学を特定できず',r.schoolNotFound)+stat('未找到指标|Metric not found|指標なし',r.metricNotFound)+
    stat('缺少适用年份|No matching period|該当年なし',r.periodNotFound)+stat('缺少相同统计范围|No matching scope|対象範囲が異なる',r.scopeNotFound));
  const submitted=list('quality','已提交 · 指标|Submissions · metrics|提出済みの指標',r.submitted,
    stat('候选指标|Candidate metrics|候補の指標',r.candidates)+stat('需复核指标|Metrics to check|要確認の指標',r.inReview)+
    stat('涉及排名参数|Scoring parameters|評価指標',r.directInputs)+
    heading4('证据记录|Evidence records|根拠の件数')+stat('待核记录|Awaiting review|確認待ち',r.held)+
    stat('补充线索|Other leads|参考情報',r.leads)+stat('已核准|Approved|承認済み',r.approved)+stat('已撤回|Withdrawn|撤回済み',r.revoked));
  const impact=list('scores','排名输入对照|Ranking input check|評価入力の比較',r.baselineRetained+r.baselineMissing,
    stat('沿用原值|Retained inputs|元の値を維持',r.baselineRetained)+stat('保留缺失|Kept missing|欠損のまま',r.baselineMissing)+
    stat('存档成绩 · 高校|Archived scores · schools|記録済みスコア・大学',r.scoreRows)+stat('分数变化 · 高校|Score changes · schools|スコア変動・大学',r.scoreChanges)+
    stat('名次变化 · 高校|Rank changes · schools|順位変動・大学',r.rankChanges));
  const events=list('events','故障事件|Incidents|障害件数',r.events,
    stat('已恢复|Recovered|復旧済み',r.recovered)+heading4('待处理事件|Open incidents|未解決の障害')+
    stat('搜索|Search|検索',r.searchIssues)+stat('读取与下载|Fetch & download|取得とダウンロード',r.readIssues)+
    stat('解析与校验|Parsing & validation|解析と検証',r.parseIssues)+stat('运行环境|Runtime|実行環境',r.runtimeIssues)+
    stat('模型与网关|Model & gateway|モデルとゲートウェイ',r.gatewayIssues));
  const usage=list('usage','采集与用量|Collection and usage|収集と使用量',null,
    stat('网络步骤|Web steps|ウェブ処理',r.webSteps)+stat('调用模型的高校|Schools using the model|モデルを使用した大学',r.modelSchools)+
    stat('模型请求|Model requests|モデル呼び出し',r.requests)+stat('已对账|Reconciled|照合済み',r.verified)+
    stat('累计 Token|Total tokens|累計トークン',r.allTokens)+stat('近 24 小时请求|Requests · 24 h|24時間の呼び出し',r.calls)+
    stat('近 24 小时 Token|Tokens · 24 h|24時間のトークン',r.tokens));
  const archive=r.archive?list('archive','往期预算 · 校年|Budget pilot · school-years|予算試行・大学年度',r.archive.total,researchDetail(r.archive)):'';
  return intro+bar+signals+subtitle+states+'<div class="rankBreakdown">'+school+absent+submitted+events+impact+usage+archive+'</div>'+
    instant('最近结算|Last result|直近の終了',r.progressAt);
}
function researchDetail(f){
  const period=number(f.firstYear)&&number(f.lastYear)?f.firstYear+(f.firstYear===f.lastYear?'':'–'+f.lastYear):'';
  const knownReview=number(f.candidates)&&number(f.review);
  const split=knownReview&&f.completed>0?'<div class="outcome" aria-hidden="true"><i></i><i></i><i></i></div>':'';
  const breakdown=knownReview?heading4('复核结果|Review outcomes|確認結果')+split+
    '<div class="verdicts"><span>'+t('候选|Candidates|候補')+' <b>'+fmt(f.candidates)+'</b></span>'+
    '<span>'+t('留审|For review|要確認')+' <b>'+fmt(f.review)+'</b></span>'+
    (f.unreviewed?'<span>'+t('待复核|Awaiting review|確認前')+' <b>'+value(f.unreviewed)+'</b></span>':'')+'</div>':'';
  return '<p class="context">'+t('高校预算试跑|University budget pilot|大学予算の試行')+' · '+period+' · '+value(f.schools)+
    t(' 所| universities| 校')+'</p>'+
    progressLine(f,'已结算年度任务|School-years finished|大学・年度別の終了数')+
    readouts(known(f,'succeeded','执行成功|Successful|実行成功')+known(f,'failed','执行失败|Failed|実行失敗')+
      (f.unstarted?known(f,'unstarted','未启动|Not started|未開始'):'')+
      (f.unresolved?known(f,'unresolved','待对账|Unresolved|照合待ち'):''))+
    breakdown+heading4('本批次用量|Batch usage|バッチ累計')+
    readouts(pair('模型请求|Model calls|モデル呼び出し',value(f.allCalls))+pair('累计 Token|Total tokens|累計トークン',value(f.allTokens)))+
    row('<small>'+t('近 24 小时请求|Calls in 24 h|24時間の呼び出し')+'</small>','<b>'+value(f.calls)+'</b>')+
    instant('最近结算|Last result|直近の終了',f.progressAt)+taskLists(f);
}
function alumniCoverage(f){
  if(!number(f?.total))return '';
  return heading4('离线候选范围|Offline candidate pool|候補抽出の対象')+
    instant('扫描启动|Scan started|走査開始',f.start)+
    readouts(known(f,'total','全部学校|All schools|全大学')+known(f,'official','正式榜单学校|Ranked schools|本ランキング掲載校')+
      (number(f.official)&&f.official<=f.total?pair('扩展学校|Additional schools|追加対象校',fmt(f.total-f.official)):'')+
      (number(f.pools)&&f.pools<=f.total?pair('待处理学校|Schools remaining|未処理の大学',fmt(f.total-f.pools)):''))+
    progressLine({completed:f.pools,total:f.total},'已处理学校|Schools processed|処理済みの大学')+
    progressLine({completed:f.shards,total:f.shardsTotal},'已扫描分片|Shards scanned|処理済みの分割データ')+
    readouts(known(f,'relations','就读关系|Education links|在籍関係')+known(f,'matched','图谱匹配|Graph matches|グラフ照合済み')+
      known(f,'single','单语覆盖|One language|1言語')+known(f,'bilingual','双语覆盖|Both languages|2言語')+
      known(f,'unranked','无法排序|Unranked|順位未確定')+known(f,'candidates','候选席位|Candidate entries|候補延べ人数')+
      known(f,'unique','唯一人物|Distinct people|実人数'));
}
const offlineStage=f=>['scan','match','rank'].includes(f.stage);
function alumniState(f){
  if(f.stage==='rank'&&f.state==='done')return t('候选排序已完成|Candidate ranking complete|候補者の順位付け完了');
  const stage={
    scan:'扫描分片|Scanning shards|分割データの処理',match:'匹配条目|Matching articles|記事の照合',
    rank:'候选排序|Ranking candidates|候補の順位付け',review:'人物核验|Person checks|人物の確認',
    vision:'照片核验|Photo checks|写真の確認',translate:'三语简介|Trilingual profiles|3言語の紹介文',
    fetch:'获取照片|Retrieving photos|写真の取得',compose:'制作拼图|Composing images|画像の合成',
    upload:'上传与核验|Upload and verification|アップロードと確認',publish:'发布|Publication|公開',withdraw:'撤回|Withdrawal|公開取り消し'
  };
  const state=t(flowState[f.state]||states.missing);
  return Object.hasOwn(stage,f.stage)?t(stage[f.stage])+' · '+state:state;
}
function alumniSummary(f){
  const lines=[];
  const schools=x=>number(x?.completed)&&number(x.total)&&x.completed<=x.total
    ?fmt(x.completed)+' / '+fmt(x.total)+t(' 校| schools|校'):'';
  if(schools(f))lines.push(t(offlineStage(f)?'离线处理 |Offline |オフライン処理 ':'本批处理 |Batch |今回の処理 ')+schools(f));
  if(number(f.published))lines.push(t('已展示学校 |Schools featured |掲載校数 ')+fmt(f.published));
  if(schools(f.offline))lines.push(alumniState(f.offline)+' · '+schools(f.offline));
  return lines.map(line=>'<small>'+line+'</small>').join('');
}
function alumniDetail(f){
  const reason={
    input:'等待下次输入|Awaiting next input|次の入力待ち',budget:'等待预算|Awaiting budget|予算待ち',
    receipt:'等待回执|Awaiting receipts|受領確認待ち',rate:'限流等待|Rate limit pause|利用制限による待機',
    network:'网络重试|Network retry|通信の再試行',review:'等待核验|Awaiting checks|確認待ち',
    storage:'存储重试|Storage retry|保存の再試行',validation:'检查数据|Checking data|データの確認'
  };
  const counts=fields=>readouts(Object.entries(fields).map(([key,label])=>known(f,key,label)).join(''));
  const money=(key,label)=>number(f[key])?pair(label,'$'+(f[key]/1e6).toFixed(6)):'';
  const waiting=f.state==='done'||f.state==='waiting';
  const message=Object.hasOwn(reason,f.reason)?reason[f.reason]:waiting?reason.input:null;
  return heading4('数据处理|Data processing|データ処理')+
    (message?'<p>'+t(message)+'</p>':'')+
    (typeof f.version==='string'&&/^[a-f0-9]{8}$/.test(f.version)?pair('数据版本|Data version|データ版',f.version):'')+
    instant('本批启动|Batch started|開始時刻',f.start)+instant('最近心跳|Last heartbeat|最終心拍',f.heartbeat)+
    instant('上次完成|Last completion|前回の完了',f.lastDone)+instant('上次发布|Last publication|前回の公開',f.lastPublish)+
    (offlineStage(f)?'':progressLine(f,'本批已处理学校|Batch schools processed|今回の処理済み大学'))+
    progressLine({completed:f.published,total:f.total},'本批已展示学校|Schools featured in this batch|今回の掲載校数')+
    (number(f.published)&&number(f.total)&&f.total?readouts(pair('发布率|Publication rate|公開率',(100*f.published/f.total).toFixed(1)+'%')):'')+
    counts({full:'满 16 人|16 alumni|16人',partial:'1 至 15 人|1–15 alumni|1～15人',people:'已发布人次|Published entries|掲載延べ人数',
      empty:'无人合格|No eligible alumni|該当者なし',deferred:'暂缓学校|Deferred schools|保留校',failed:'失败学校|Failed schools|失敗校',
      withdrawn:'已撤回学校|Withdrawn schools|取り消し校',rebuild:'待重制学校|Awaiting rebuild|再作成待ちの大学'})+
    progressLine({completed:f.checked,total:f.claimed},'已核验 / 已领取人次|Checked / claimed entries|確認済み / 着手済み延べ人数')+
    counts({reused:'复用|Reused|再利用',pending:'待复核|Review queue|再確認待ち',retry:'待重试|Retries due|再試行待ち',
      personPassed:'人物通过|People approved|人物承認済み',personPending:'人物待办|People pending|人物確認待ち',
      photoPassed:'照片通过|Photos approved|写真承認済み',photoPending:'照片待办|Photos pending|写真確認待ち',
      textPassed:'简介通过|Profiles approved|紹介文承認済み',textPending:'简介待办|Profiles pending|紹介文確認待ち',
      sprites:'已制图学校|Composites ready|画像作成済みの大学',verified:'已验回学校|Storage verified|保存確認済みの大学'})+
    counts({requests:'本批请求|Batch requests|今回のリクエスト',receipts:'待确认回执|Pending receipts|受領確認待ち',
      tokens:'本批已核账 Token|Settled batch tokens|今回の確定トークン',backoff:'退避秒数|Retry delay (s)|再試行までの秒数',
      quota24h:'近 24 小时已扣额度|Quota charged · 24 h|過去24時間の消費枠'})+
    readouts(money('costMicros','已核账费用（美元）|Settled cost (USD)|確定費用（米ドル）')+
      money('budgetMicros','剩余预算（美元）|Remaining budget (USD)|残り予算（米ドル）'))+
    (number(f.offline?.total)?heading4(alumniState(f.offline)):'')+
    alumniCoverage(offlineStage(f)?f:f.offline);
}
function flowDetail(key,f={state:'missing'}){
  const r=key==='research'?currentResearch(f):null;
  const unavailable=['missing','stale','unconnected'].includes(f.state);
  const state=key==='alumni'?alumniState(f):key==='research'&&!r&&!unavailable
    ?t('往期预算 · 校年|Budget pilot · school-years|予算試行・大学年度')
    :t(flowState[r?.state||f.state]||states.missing);
  const title=row('<h3>'+t(flowNames[key])+'</h3>','<small class="detailState">'+state+'</small>');
  if(r)return title+rankingPanel(r)+instant('采样时间|Sampled|集計時刻',r.at);
  if(unavailable)return title+'<p>'+t(f.state==='unconnected'?'等待独立采集记录|Awaiting collection records|収集記録を待っています':
    f.state==='stale'?'等待新一期采样|Awaiting a fresh sample|次の集計を待っています':'等待采样数据|Awaiting data|集計待ち')+'</p>';
  const stamp=instant('采样时间|Sampled|集計時刻',f.at);
  if(key==='alumni')return title+alumniDetail(f)+stamp;
  if(key==='research')return title+'<p class="awaiting">'+t('排名补采等待有效采样|Awaiting a valid ranking sample|ランキング補完の集計待ち')+'</p>'+(number(f.total)?researchDetail(f):'')+stamp;
  const measured=key==='discovery'&&number(f.coverageAt);
  const info={
    ranking:'高校采集种子 · 按学校去重|Collection seeds · unique universities|収集対象校・大学単位で集計',
    refresh:'已发布名单与当日种子的交集|Published schools eligible for collection|掲載大学のうち当日の収集対象校',
    profile:'Wikipedia 正文和信息框 · 中英日|Wikipedia · ZH / EN / JA|Wikipedia 本文・情報欄 · 中英日',
    translation:'标题与摘要 · 队列按标题计|Titles and summaries · title queue|見出しと要約・待機件数は見出しのみ',
    discovery:'按院校核验新闻源|News sources checked by university|大学ごとにニュース配信元を確認',
    campus:'当前轮次 · 按学校统计|Current cycle · universities|現在の巡回・大学単位で集計'
  };
  let details='';
  if(key==='ranking'){
    if([f.total,f.completed,f.structured].every(number)&&f.total>=f.structured&&f.completed>=f.structured){
      details=progressLine({total:f.total-f.structured,completed:f.completed-f.structured},
        '有站点学校已处理|Schools with pages processed|記事のある大学の処理数');
    }
    details+=readouts(known(f,'withValues','有数值|With values|数値あり')+known(f,'empty','空值|Empty|数値なし')+
      known(f,'structured','仅结构化|Structured only|構造化のみ')+known(f,'held','暂缓|On hold|保留')+
      known(f,'noPage','无页面|Page missing|記事なし')+known(f,'failed','失败|Failed|失敗'));
  }else if(key==='refresh'){
    details=readouts(known(f,'reused','基线复用|Baseline reuse|基準データ再利用')+known(f,'succeeded','已完成|Completed|完了')+
      known(f,'dead','死信|Dead letters|再試行上限')+known(f,'approved','核准名单|Approved list|承認校数')+
      (f.unstarted?known(f,'unstarted','未启动|Not started|未開始'):''))+
      instant('上次完整扫描|Last full scan|前回の全件確認',f.lastScanAt);
  }else if(key==='profile'&&number(f.exported)){
    details=readouts(known(f,'exported','已导出|Exported|出力済み')+known(f,'blocked','校验拦截|Blocked|検証保留')+
      known(f,'executionFailed','执行失败|Failed|実行失敗'));
  }else if(key==='campus'){
    details=readouts(known(f,'succeeded','成功|Succeeded|成功')+known(f,'noCandidate','无候选|No candidates|候補なし')+
      known(f,'failed','失败|Failed|失敗')+known(f,'activeBatchPending','本批待处理|Open batch left|処理中の組の残り')+
      known(f,'photos','本轮候选图片|Cycle candidates|今回の候補画像')+known(f,'withPhotos','有图院校|With photos|写真取得校')+
      known(f,'dailySelected','日常入选图片|Daily selections|日次採用画像'))+
      (number(f.published)?heading4('增量发布|Photo publication|追加公開')+readouts(
      known(f,'published','已发布图片|Photos published|公開画像')+known(f,'publishedSchools','覆盖院校|Universities|掲載大学')+
      known(f,'publishPending','待上传|Pending|待機')+known(f,'publishErrors','错误重试|Retrying|再試行中')):'');
  }else{
    details=readouts(known(f,'failed',measured?'24 小时巡检异常|Check issues · 24 h|24時間の確認異常':'失败或阻塞|Failed or blocked|失敗・保留')+
      (number(f.enqueued)&&f.enqueued!==f.total?known(f,'enqueued','已入队|Enqueued|キュー済み'):'')+
      known(f,'sources','有新闻源的院校|With news sources|配信元あり')+known(f,'retries','待重试|Awaiting retry|再試行待ち'));
  }
  return title+'<p>'+t(info[key]||'')+'</p>'+progressLine(f,key==='discovery'?'已巡检院校|Universities checked|確認済み大学':'已结算|Finished|終了')+
   details+taskLists(f)+
   (number(f.tokens)?heading4('近 24 小时用量|Usage · 24 h|直近24時間の使用量')+
    readouts(known(f,'tokens','Token|Tokens|トークン')+known(f,'meteredCalls','已计量请求|Metered calls|計測済み')+
      (measured?known(f,'calls','全部请求|All calls|全呼び出し'):'')):'')+
   (measured?instant('调度更新|Schedule updated|スケジュール更新',f.coverageAt):stamp);
}
const compact=matchMedia('(max-width: 960px)');
function workflowView(s){
 const m=s.data.model||{},keys=['ranking','research','refresh','profile','campus','discovery','translation'];
 const w=Object.fromEntries(keys.map(k=>[k,s.workflows?.[k]||{state:'missing'}]));
 const rank=currentResearch(w.research);
 w.research=rank||{state:'missing'};
 const alerts=[];
 for(const k of keys){
   const f=w[k];
   if(f.dailyPartial)alerts.push(t('相册批次部分完成|Photo batch partly complete|写真の一部を処理'));
   else if(f.dailyFailed)alerts.push(t('相册批次失败|Photo batch failed|写真バッチ失敗'));
   if(f.publishErrors||f.publishAt&&s.time-f.publishAt>600)alerts.push(t('图片发布异常|Photo publishing needs attention|写真公開を確認'));
   if(['stopped','missing','stale'].includes(f.state)||k==='alumni'&&['interrupted','failed'].includes(f.state))alerts.push(t(flowNames[k])+' · '+t(flowState[f.state]));
 }
 const delta=number(m.h1)&&m.h2>0?((m.h1/m.h2-1)*100).toFixed(1)+'%':'—';
 const heat=bins=>!Array.isArray(bins)||bins.length!==24||!number(s.window?.start)?'—':'<span class="heat">'+bins.map((v,i)=>{
   const label=date(s.window.start+i*3600).slice(5,13)+':00 · '+value(v);
   return '<i title="'+label+'" aria-label="'+label+'" class="l'+(v?Math.ceil(Math.sqrt(v/Math.max(...bins))*4):0)+'"></i>';
 }).join('')+'</span>';
 const live=keys.filter(k=>w[k].state==='running').length;
 const details='<aside id="detail" tabindex="-1" aria-label="'+t('工作流详情|Workflow details|処理の詳細')+'">'+flowDetail(chosen,s.workflows?.[chosen]||{state:'missing'})+'</aside>';
 const line=k=>{
   const f=w[k],tone=f.state==='running'||f.state==='complete'?'on':['backoff','attention','stopped','missing','stale'].includes(f.state)?'issue':'';
   const result=number(f.completed)&&number(f.total)?value(f.completed)+' / '+value(f.total):'';
   const problem=number(f.failed)&&f.failed>0?value(f.failed)+t(k==='discovery'?' 次巡检异常| check issues| 件の確認異常':k==='refresh'||k==='research'?' 项失败| failed| 件失敗':' 项异常| issues| 件要確認'):'';
   const amount=k==='alumni'?'':k==='research'&&rank?result+t(' 项| metrics| 指標'):result;
   const meta=[amount,problem].filter(Boolean).map(text=>'<span>'+text+'</span>').join('');
   return '<button class="flowline" data-flow="'+k+'" aria-controls="detail" aria-pressed="'+(chosen===k)+'">'+
   '<span class="flowLabel"><b>'+(k==='research'?'Research Agent':t(flowNames[k]))+'</b>'+(k==='alumni'?alumniSummary(f):'')+(meta?'<small>'+meta+'</small>':'')+'</span>'+
   '<span class="'+tone+'">'+(k==='alumni'?alumniState(f):t(flowState[f.state]||states.missing))+'</span><span>'+value(f.active)+' / '+value(f.backlog)+'</span><span>'+value(k==='alumni'?f.tokens24h:f.tokens)+'</span><span>'+heat(f.hours)+'</span></button>';
 };
 return '<section id="flows">'+cohortsView(s.cohorts)+
 '<div class="monitor"><div class="overview">'+row('<h3>'+t('Agent 工作流|Agent workflows|Agent ワークフロー')+'</h3>',
   '<span class="flowTools"><small>'+value(live)+' / '+keys.length+t(' 运行中| running| 稼働中')+'</small>'+
   '<a href="https://api.unirank.net/api/v1/operations" target="_blank" rel="noopener">API ↗</a></span>')+
 '<div class="flowline titles"><span>'+t('工作流 · 已结算 / 总量|Workflow · finished / total|処理・終了 / 合計')+'</span><span>'+t('状态|State|状態')+'</span><span>'+t('执行 / 排队|Live / Queue|実行 / 待ち')+'</span><span>Token · 24 h</span><span>'+t('每小时结束数|Hourly results|毎時の終了数')+'</span></div>'+
 keys.map(k=>line(k)+(compact.matches&&chosen===k?details:'')).join('')+
 '<p>'+t('每格代表一小时，最右侧是本小时。颜色越深，该工作流结束的任务越多。横线表示无数据。|Each cell is one hour, with the current hour on the right. Darker cells mean more results in that workflow. A dash means unavailable.|1マスは1時間で、右端が現在の時間帯です。濃い色ほど終了数が多く、横線は未集計を表します。')+'</p></div>'+
 (compact.matches?'':details)+'</div>'+
 (alerts.length?'<div class="notice">'+alerts.map(a=>'<span>'+a+'</span>').join('')+'</div>':'')+
 '<div class="kpis">'+pair('今日共享 Token|Shared tokens today|本日の共有 Token',value(m.d0))+
 pair('上一完整小时 Token|Last full hour · tokens|直前の1時間 Token',value(m.h1))+
 pair('较前一小时|Hourly change|前時比',delta)+pair('运行中的工作流|Running workflows|実行中のフロー',fmt(live)+' / '+keys.length)+'</div></section>';
}
function markOutcome(){
  const f=snapshot?.workflows?.research,track=main.querySelector('.outcome');
  if(track&&f&&[f.candidates,f.review,f.unreviewed].every(number)){
    track.style.gridTemplateColumns=[f.candidates,f.review,f.unreviewed].map(v=>v+'fr').join(' ');
  }
}
main.addEventListener('click',event=>{
 if(event.target.closest('[data-retry]')){refresh();return}
 const b=event.target.closest('[data-flow]');
 if(!b||!snapshot||!Object.hasOwn(flowNames,b.dataset.flow))return;
 chosen=b.dataset.flow;
 main.querySelectorAll('[data-flow]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
 const detail=document.querySelector('#detail');
 detail.innerHTML=flowDetail(chosen,snapshot.workflows?.[chosen]||{state:'missing'});
 markOutcome();
 if(compact.matches){
   b.after(detail);
   detail.focus({preventScroll:true});
   b.scrollIntoView({block:'start'});
 }
});
compact.addEventListener('change',()=>{if(snapshot)render()});

const channels={googleNews:'Google News RSS',gdelt:'GDELT'};
const reading={...flowState,waiting:'等待调度|Scheduled|実行待ち',budget:'已达上限|Limit reached|上限到達'};
const reasons={
  ok:states.ok,empty:'空列表|Empty list|結果なし','rate-limit':'限流|Rate limited|速度制限',
  denied:'访问受限|Access restricted|アクセス制限',network:'连接异常|Connection issue|接続エラー',
  invalid:'格式异常|Invalid format|形式エラー',unresolved:'原文待确认|Original unconfirmed|原文確認中',
  metadata:'原文信息不符|Article mismatch|記事情報の不一致',other:'其他|Other|その他'
};
const measures={
  requests:'检索次数|Searches|検索回数',covered:'去重院校|Distinct universities|大学数（重複除外）',
  withResults:'有结果院校|With results|結果ありの大学',raw:'列表条目|List entries|一覧の件数',
  parsed:'通过解析|Parsed|解析済み',matched:'匹配原文（去重）|Distinct originals matched|一致した原文（重複除外）',
  duplicates:'重复|Duplicates|重複',quarantine:'隔离|Isolated|隔離',
  pending:'新增待审|New for review|新規審査待ち',published:'正式发布|Published|公開済み'
};
let channel='googleNews',period=7,metric='pending';
const unknown=()=>t('未知|Unknown|不明');
const amount=n=>number(n)?fmt(n):unknown();
const stamp=n=>number(n)?date(n):unknown();
const facts=(x,keys)=>'<div class="facts">'+keys.map(k=>pair(measures[k],amount(x[k]))).join('')+'</div>';
const option=(kind,id,label,on)=>'<button data-choice="'+kind+'" data-id="'+id+'" aria-pressed="'+on+'">'+label+'</button>';
function historyView(x,now){
  const history=new Map((x.history||[]).map(day=>[day.day,day]));
  const days=Array.from({length:period},(_,i)=>date(now-(period-1-i)*86400).slice(0,10));
  const values=days.map(d=>history.get(d)?.[metric]);
  const peak=Math.max(1,...values.filter(number));
  const bars=days.map((day,i)=>{
    const v=values[i], h=number(v)?Math.max(2,v/peak*90):0;
    return '<svg viewBox="0 0 16 96" preserveAspectRatio="none" role="img"><title>'+day+' · '+amount(v)+'</title>'+
      (h?'<rect x="1" y="'+(96-h)+'" height="'+h+'" width="14" rx="1"/>':'<path d="M2 92H14"/>')+'</svg>';
  }).join('');
  return row('<h3>'+t('每日趋势|Daily trend|日別推移')+'</h3>','<div class="choices">'+
    [7,30,90].map(n=>option('period',n,n+t(' 日| days|日'),period===n)).join('')+'</div>')+
    '<div class="choices">'+['requests','withResults','parsed','pending','published'].map(k=>option('metric',k,t(measures[k]),metric===k)).join('')+'</div>'+
    '<div class="series">'+bars+'</div>'+row('<small>'+days[0]+'</small><small>— '+unknown()+'</small>','<small>'+days.at(-1)+'</small>')+
    disclosure('history',measures[metric],days.map((d,i)=>row('<time>'+d+'</time>','<b>'+amount(values[i])+'</b>')).reverse());
}
function disclosure(id,label,items){
  return '<details data-list="'+id+'"><summary>'+t(label)+' · '+items.length+'</summary>'+items.join('')+'</details>';
}
function schoolName(r){return safe(r.name?.[select.value]||r.name?.[1]||r.name?.[0]||unknown())}
function collectionView(s){
  const sources=s.collections,legacy=s.data['news-aggregate'];
  const intro='<h2>'+t('数据采集|Data collection|データ収集')+'</h2>';
  if(!sources)return intro+'<section class="card">'+heading(labels['news-aggregate'],legacy||{state:'missing'})+
    pair(measures.pending,amount(legacy?.added))+'</section>';
  const global=sources.googleNews?.today?sources.googleNews:sources.gdelt||{};
  const x=sources[channel]||{}, today=x.today, compare=x.compare;
  const details=today?'<h3>'+channels[channel]+' · '+t('今日转化|Today’s funnel|本日の内訳')+'</h3>'+
    facts(today,['raw','parsed','matched','duplicates','quarantine','pending','published'])+
    '<small>'+t('待审与发布按发生日统计，其余按检索日统计。|Review additions and publications use event dates. Other counts use search dates.|審査待ちへの追加と公開は発生日、その他は検索日で集計します。')+'</small>'+
    (compare?'<p>GNews · '+t('同批对照次数|Same-response comparisons|同一応答の比較回数')+' '+amount(compare.runs)+' · '+
      t('共同条目|Shared entries|共通項目')+' '+amount(compare.shared)+' · '+t('仅计入 RSS 一次|Counted once under RSS|RSS に一度だけ集計')+'</p>':'')+
    historyView(x,s.time)+
    disclosure('alerts','今日异常（最近）|Recent issues today|本日の直近の異常',(x.anomalies||[]).map(r=>
      row('<b>'+schoolName(r)+'</b>','<small>'+stamp(r.at)+' · '+t(reasons[r.reason]||reasons.other)+'</small>')))+
    disclosure('schools','今日院校明细（最近）|Recent universities today|本日の直近の大学別詳細',(x.schools||[]).map(r=>
      '<article>'+row('<b>'+schoolName(r)+'</b>','<small>'+(r.reason?t(reasons[r.reason]||reasons.other):'')+' '+(r.lastAt?stamp(r.lastAt):'')+'</small>')+
      facts(r,['requests','parsed','pending','duplicates','quarantine'])+'</article>')):'';
  return intro+'<section id="collection" class="card">'+
    row('<h3>'+t(labels['news-aggregate'])+'</h3>','<small>'+t('今日 · 北京时间|Today · Beijing time|本日 · 北京時間')+'</small>')+
    '<div class="facts limits">'+pair('今日请求 / 共享日上限|Requests today / shared daily limit|本日のリクエスト / 共通日次上限',amount(global.httpUsed)+' / '+amount(global.httpLimit))+
    pair('最短间隔（秒）|Minimum gap (s)|最短間隔（秒）',amount(global.gapSeconds))+
    pair('下次调度|Next run|次回実行',stamp(global.nextRunAt))+pair('原文核验队列|Originals queued|原文確認待ち',amount(sources.googleNews?.queue))+'</div>'+
    '<div class="channel-grid">'+Object.entries(channels).map(([k,title])=>{
      const c=sources[k]||{state:'missing'},d=c.today;
      return '<article>'+row('<h3>'+title+'</h3>',badge({state:['running','waiting','idle'].includes(c.state)?'ok':c.state},reading[c.state]||states.missing))+
        (d?facts(d,['pending','published','covered','withResults'])+'<div class="facts">'+
        pair(measures.requests,amount(d.requests))+
        pair('本轮覆盖 / 在榜院校|Cycle coverage / ranked|今期の収集校 / 掲載校',amount(c.cycleCovered)+' / '+amount(c.totalSchools))+
        pair('待审总数|Awaiting review|審査待ち総数',amount(c.pendingTotal))+pair('检索失败|Failed searches|検索失敗',amount(d.failed))+
        pair('上次检索|Last search|前回検索',stamp(c.lastAt))+pair(c.backoffUntil?'退避至|Backoff until|再試行待ち期限':'下次可检索|Next eligible|次回検索可能',stamp(c.backoffUntil||c.nextAt))+'</div>':'')+'</article>';
    }).join('')+'</div><div class="choices">'+Object.entries(channels).map(([k,title])=>option('channel',k,title,k===channel)).join('')+'</div>'+details+'</section>';
}
main.addEventListener('click',event=>{
  const button=event.target.closest('[data-choice]');
  if(!button)return;
  const {choice,id}=button.dataset;
  if(choice==='channel')channel=id;
  if(choice==='period')period=Number(id);
  if(choice==='metric')metric=id;
  render();
});

let media;
const mediaStates={...flowState,partial:'部分完成|Partial|一部完了',degraded:'运行受限|Degraded|一部制限',
  error:'错误|Error|エラー',unavailable:states.missing};
function mediaView(){
  if(!media)return '';
  const x=media;
  const label='社交账号与视频|Social accounts & videos|SNSアカウントと動画';
  const state=typeof x.state==='string'&&Object.hasOwn(mediaStates,x.state)?x.state:'missing';
  const timestamp=(label,v)=>typeof v==='string'&&/^\d{4}-\d\d-\d\dT/.test(v)?instant(label,Math.floor(Date.parse(v)/1000)):'';
  const coverage=progressLine({completed:x.schools_verified,total:x.schools_total},'已核验高校|Verified universities|確認済み大学');
  return '<section id="social-media"><h2>'+t(label)+'</h2><div class="grid"><div class="card">'+
    row('<h3>'+t('账号核验|Account verification|アカウント確認')+'</h3>',badge({state},mediaStates[state]))+
    coverage+readouts((coverage?'':known(x,'schools_verified','已核验高校|Verified universities|確認済み大学')+
      known(x,'schools_total','高校总数|Universities|大学総数'))+
      known(x,'accounts_pending','待核验账号|Pending accounts|確認待ち')+known(x,'conflicts','冲突|Conflicts|競合'))+
    '</div><div class="card"><h3>'+t('视频同步|Video sync|動画同期')+'</h3>'+readouts(
      known(x,'channels_due','待同步频道|Channels due|同期待ちチャンネル')+known(x,'channels_synced','已同步频道|Channels synced|同期済みチャンネル')+
      known(x,'videos_new','新增视频|New videos|新着動画')+known(x,'videos_removed','移除视频|Removed videos|削除動画')+
      known(x,'series_count','系列|Series|シリーズ')+known(x,'errors','错误|Errors|エラー'))+
    timestamp('最近成功|Last success|最終成功',x.last_success_at)+
    '</div><div class="card"><h3>'+t('用量与额度|Usage & quotas|利用量と上限')+'</h3>'+readouts(
      known(x,'search_used','搜索用量|Search usage|検索使用量')+known(x,'search_limit','搜索额度|Search limit|検索上限')+
      known(x,'read_used','读取用量|Read usage|読み取り使用量')+known(x,'read_limit','读取额度|Read limit|読み取り上限')+
      known(x,'agent_calls','Agent 调用|Agent calls|エージェント呼び出し')+known(x,'proxy_fallbacks','代理回退|Proxy fallbacks|プロキシ切り替え'))+
    timestamp('更新时间|Updated|更新日時',x.updated_at)+'</div></div></section>';
}

function render(){
  const opened=[...main.querySelectorAll('details[open]')].map(el=>el.dataset.list);
  const focusList=document.activeElement?.closest('details[data-list]')?.dataset.list;
  const focusChoice=document.activeElement?.dataset.choice;
  const focusKey=document.activeElement?.dataset.flow;
  const detailFocused=document.activeElement?.id==='detail';
  document.documentElement.lang=['zh-CN','en','ja'][select.value];
  document.title=t(title)+' · UniRank';
  const d=snapshot?.data;
  indicator.className=d&&!refreshFailed?'':'warn';
  indicator.textContent=t(d
    ?refreshFailed?'状态更新不可用|Status refresh unavailable|状態を更新できません':'已连接|Connected|接続中'
    :loadState==='loading'?'正在读取状态|Loading status|状態を読み込み中':'状态暂不可用|Status unavailable|状態を取得できません');
  const intro=row('<h1>'+t(title)+'</h1>','<time>'+t('北京时间|Beijing time|北京時間')+' · '+
    (d?date(snapshot.time)+' · ':'')+t('每 30 秒刷新|Refresh every 30s|30秒ごとに更新')+'</time>');
  if(!d){
    const loading=loadState==='loading';
    main.innerHTML=intro+'<section class="card load-state" role="'+(loading?'status':'alert')+'"><h2>'+
      t(loading?'正在读取工作流状态|Loading workflow status|ワークフロー状態を読み込み中':'状态暂不可用|Status unavailable|状態を取得できません')+
      '</h2><p>'+t(loading?'正在连接状态记录。|Connecting to current status records.|最新の状態を取得しています。':
        '状态记录未加载。请重新尝试。|Status records did not load. Retry to check again.|状態を読み込めませんでした。再試行してください。')+
      '</p>'+(!loading?'<button type="button" class="retry" data-retry>'+t('重新读取|Retry|再読み込み')+'</button>':'')+'</section><div data-media>'+mediaView()+'</div>';
    return;
  }
  const get=k=>d[k]||{state:'missing'};
  const model=get('model'),disc=get('discovery'),tr=get('translation');
  const dispatch=number(snapshot.workflows?.discovery?.coverageAt);
  const services=['api','collector','translator','slots','alumni-storage'].map(k=>{
    const x=get(k);
    return '<div><small>'+t(labels[k])+'</small>'+(k==='slots'&&x.state==='ok'?'<b>'+fmt(x.active)+' '+t('执行中|running|実行中')+'</b>':
      badge(x,x.state==='ok'?'运行中|Running|稼働中':null))+'</div>';
  });
  const activity=Object.keys(labels).filter(k=>k!=='alumni'&&number(get(k).last)).sort((a,b)=>get(b).last-get(a).last)
    .map(k=>'<div><time>'+date(get(k).last)+'</time><b>'+t(labels[k])+'</b>'+badge(get(k))+'</div>');
  main.innerHTML=intro+(refreshFailed?'<div class="notice" role="status"><span>'+
    t('状态更新暂不可用，继续显示最近读取的记录。|Status refresh is unavailable. Showing the last loaded records.|状態を更新できないため、最後に読み込んだ記録を表示しています。')+
    '</span><button type="button" class="retry" data-retry>'+t('重新读取|Retry|再読み込み')+'</button></div>':'')+workflowView(snapshot)+collectionView(snapshot)+
    '<div class="grid top"><section class="card lead">'+heading(labels.model,model)+
    (model.state==='ok'?'<small>'+t('今日 Token|Tokens today|本日 Token')+'</small><strong>'+fmt(model.d0)+'</strong><small>'+
      t('累计 Token|Total tokens|累計 Token')+'</small><b>'+fmt(model.total)+'</b>'+foot(start(model)+
      '<p>'+t('成功请求的输入与输出|Input and output of successful requests|成功したリクエストの入出力')+'</p>'):'')+
    '</section><section class="card">'+graph(model)+'</section></div>'+
    '<h2>'+t('内容与数据|Content & data|コンテンツとデータ')+'</h2><div class="grid">'+['news','photos','catalog'].map(k=>content(k,get(k))).join('')+'</div>'+
    '<div data-media>'+mediaView()+'</div><h2>'+t('服务与批处理|Services & batches|サービスとバッチ処理')+'</h2><div class="band">'+services.join('')+'</div>'+
    '<div class="grid batches"><section class="card">'+heading('模型调用|Model requests|モデル呼び出し',model)+
    (model.state==='ok'?'<div class="split">'+pair('今日请求|Today|本日',fmt(model.tasks))+pair(success,rate(model))+pair('失败|Failures|失敗',fmt(model.tasks-model.ok))+'</div>'+latest(model):'')+
    '</section><section class="card">'+heading(labels.discovery,disc)+
    (number(disc.tasks)?'<div class="split">'+pair('已巡检院校|Universities checked|確認済み大学',fmt(disc.tasks))+
      pair(dispatch?'已有新闻源的院校|Universities with news sources|配信元がある大学':'活跃|Active|稼働中',fmt(disc.ok))+
      (dispatch?'':pair('隔离|Quarantined|隔離',fmt(disc.anomalies)))+
      (number(disc.backlog)?pair(dispatch?'可立即巡检|Ready for checks|確認可能':'待巡检|Pending|未確認',fmt(disc.backlog)):'')+'</div><p>'+
      t(dispatch?'调度更新|Schedule updated|更新時刻':'最近巡检|Last check|直近の確認')+' '+date(disc.heartbeat)+'</p>':'')+
    '</section><section class="card">'+heading(labels.translation,tr)+
    (tr.state==='ok'?'<div class="split">'+pair('今日译文|Today|本日',fmt(tr.today))+pair('累计译文|Total|累計',fmt(tr.total))+
      pair('待译标题|Titles pending|未翻訳の見出し',fmt(tr.backlog))+'</div>'+latest(tr):'')+'</section></div>'+
    '<h2>'+t('Agent 活动|Agent activity|エージェントの稼働状況')+'</h2><div class="grid">'+agentKeys.map(k=>agent(k,get(k))).join('')+'</div>'+
    '<p>'+t('成功率按当日已结束任务计算。心跳超过 120 秒标记为过期。|Success rate covers finished tasks today. Heartbeats expire after 120 seconds.|成功率は本日の終了タスクが対象です。心拍は120秒で期限切れになります。')+'</p>'+
    '<h2>'+t('最近成功记录|Latest successes|直近の成功記録')+'</h2><section class="card activity">'+(activity.join('')||t(states.missing))+'</section>';
  markOutcome();
  if(detailFocused)main.querySelector('#detail')?.focus({preventScroll:true});
  for(const el of main.querySelectorAll('details'))el.open=opened.includes(el.dataset.list);
  if(focusList)Array.from(main.querySelectorAll('details[data-list]')).find(x=>x.dataset.list===focusList)?.querySelector('summary')?.focus({preventScroll:true});
  if(focusKey)main.querySelector('[data-flow][aria-pressed="true"]')?.focus({preventScroll:true});
  if(focusChoice)main.querySelector('[data-choice="'+focusChoice+'"][aria-pressed="true"]')?.focus({preventScroll:true});
  for(const bar of main.querySelectorAll('.bar')){
    const inspect=()=>main.querySelector('.chartInfo').textContent=bar.getAttribute('aria-label');
    bar.onfocus=bar.onmouseenter=bar.onclick=inspect;
  }
}

async function refreshMedia(){
  try{
    const res=await fetch('https://api.unirank.net/api/v1/status/social-media',
      {cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',redirect:'error',signal:AbortSignal.timeout(8000)});
    const data=res.ok?await res.json():null;
    media=typeof data?.state==='string'?data:null;
  }catch{media=null}
  const target=main.querySelector('[data-media]');
  if(target)target.innerHTML=mediaView();
}
async function refresh(){
  if(isRefreshing)return;
  isRefreshing=true;
  void refreshMedia();
  if(!snapshot){loadState='loading';render()}
  try{
    const res=await fetch('https://api.unirank.net/api/v1/operations',
      {cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(10000)});
    if(!res.ok)throw Error();
    const result=await res.json();
    if(result?.v!==1||!number(result.time)||!result.data||typeof result.data!=='object'||Array.isArray(result.data))throw Error();
    snapshot=result;
    loadedAt=Date.now();
    loadState='ready';
    refreshFailed=false;
  }catch{
    if(Date.now()-loadedAt>120000)snapshot=null;
    loadState='error';
    refreshFailed=true;
  }finally{isRefreshing=false}
  render();
}
select.onchange=render;
refresh();
setInterval(refresh,30000);
