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
let snapshot;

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
  ranking:'种子院校 · 排名参数|Ranking extraction|ランキング指標の抽出',
  profile:'三语简介与信息框|Profiles & infoboxes|3言語の紹介と情報欄',
  website:'官网与多源采集|Web research|公式サイト調査',
  translation:'新闻三语翻译|News translation|ニュース翻訳',
  discovery:'新闻源发现|News source discovery|ニュース配信元の探索',
  campus:'校园图片发现|Campus photos|キャンパス写真'
};
const flowState={...states,backoff:'等待重试|Retry wait|再試行待ち',running:'运行中|Running|実行中',queued:'排队中|Queued|待機中',
  quarantined:'待核验|Needs verification|確認待ち',deferred:'延后重试|Deferred|再試行待ち',interrupted:'已中断|Interrupted|中断',
  attention:'待处理|Review|要確認',idle:'空闲|Idle|待機',complete:'已结束|Finished|終了',
  stopped:states.down,unconnected:states.pending,done:'已完成|Done|完了',failed:'失败|Failed|失敗',blocked:'阻塞|Blocked|保留'};
let chosen='campus';
const safe=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
const value=x=>number(x)?fmt(x):'—';
function taskName(job){
  const name=job.school?.[select.value==='0'?'zh':'en'];
  return [safe(name || (job.seq?'#'+value(job.seq):'')),job.kind?t(job.kind==='title'?'标题|Title|見出し':'摘要|Summary|要約'):'',
    ['en','zh','ja'].includes(job.target)?job.target.toUpperCase():'',
    number(job.retryAt)?t('重试|Retry|再試行')+' × '+value(job.retries)+' · '+date(job.retryAt).slice(5,16):'',
    number(job.photos)?value(job.photos)+t(' 张候选| candidates| 枚の候補'):''].filter(Boolean).join(' · ')||'—';
}
function flowDetail(key,f={state:'missing'}){
  const measured=key==='discovery'&&number(f.coverageAt);
  const unavailable=['missing','stale','unconnected'].includes(f.state);
  const list=(k,label)=>'<h4>'+t(label)+'</h4>'+((f[k]||[]).map(j=>
    row('<b>'+taskName(j)+'</b>','<small>'+(number(j.at)&&k==='recent'?date(j.at).slice(5,16)+' · ':'')+t(flowState[j.result]||states.missing)+'</small>')).join('')||
    '<small>'+(unavailable?'—':f[k==='current'?'active':k==='queued'?'backlog':'completed']?
    t('暂无明细|Details unavailable|詳細なし'):t('暂无记录|No entries|記録なし'))+'</small>');
  const info={
    ranking:'全球试跑 · 两批按学校去重|Global pilot · unique schools|試行分・学校単位で集計',
    profile:'Wikipedia 正文和信息框 · 中英日|Wikipedia · ZH / EN / JA|Wikipedia 本文・情報欄 · 中英日',
    website:'初筛后启动深采，尚无独立上报|Deep research follows screening. No feed yet.|選考後に詳細調査。未接続',
    translation:'标题与摘要 · 待处理仅计标题|Titles and summaries · title queue only|見出しと要約・待ち件数は見出しのみ',
    discovery:'按院校核验新闻源|News sources checked by university|大学ごとにニュース配信元を確認',
    campus:'持续发布 · 当前补采学校按批次顺序推断|Rolling publication · current school inferred from batch order|随時公開・現在の学校は処理順から推定'
  };
  return '<h3>'+t(flowNames[key])+'</h3><p>'+t(info[key])+'</p>'+
   (number(f.total)?'<p>'+t(key==='discovery'?'已巡检院校|Universities checked|確認済み大学':'已结束|Finished|終了')+' '+fmt(f.completed)+' / '+fmt(f.total)+'</p>':'')+
   (number(f.failed)?'<p>'+t(measured?'待核验、延后或中断的巡检次数 · 24 小时|Checks needing verification, deferred or interrupted · 24 h|確認待ち・延期・中断の件数 · 24時間':'失败或阻塞|Failed or blocked|失敗・保留')+' '+fmt(f.failed)+'</p>':'')+
   (number(f.enqueued)&&number(f.total)&&f.enqueued!==f.total?'<p>'+t('已入队|Enqueued|キュー済み')+' '+fmt(f.enqueued)+'</p>':'')+
   (number(f.sources)?'<p>'+t('已有新闻源的院校|Universities with news sources|配信元がある大学')+' '+fmt(f.sources)+'</p>':'')+
   (number(f.retries)?'<p>'+t('待重试|Awaiting retry|再試行待ち')+' '+fmt(f.retries)+'</p>':'')+
   (number(f.at)?'<p><small>'+t('更新|Updated|更新')+' '+date(measured?f.coverageAt:f.at)+'</small></p>':'')+
   (key==='campus'&&number(f.failed)&&f.completed?'<p>'+t('补采达标率|Schools meeting target|目標達成率')+' '+(100*(f.completed-f.failed)/f.completed).toFixed(1)+'% ('+fmt(f.completed-f.failed)+' / '+fmt(f.completed)+')</p>':'')+
   (key==='campus'&&number(f.withPhotos)&&f.completed?'<p>'+t('补采有图率|Schools yielding photos|写真取得校の割合')+' '+(100*f.withPhotos/f.completed).toFixed(1)+'% ('+fmt(f.withPhotos)+' / '+fmt(f.completed)+')</p>':'')+
   (key==='campus'&&number(f.published)?'<p>'+t('增量发布率（含日常）|Publication rate incl. daily|公開率（日次含む）')+' '+(f.reviewTotal?(100*f.published/f.reviewTotal).toFixed(1)+'% ':'')+'('+fmt(f.published)+' / '+fmt(f.reviewTotal)+')'+' · '+fmt(f.publishedSchools)+t(' 校| schools| 校')+'</p><p>'+t('待上传 / 错误重试|Pending / retrying|待機 / 再試行')+' '+fmt(f.publishPending)+' / '+fmt(f.publishErrors)+'</p>':'')+
   (key==='campus'&&number(f.dailySelected)?'<p>'+t('日常采集入选|Daily selected|日次採用')+' '+fmt(f.dailySelected)+'</p>':'')+
   (number(f.photos)?'<p>'+fmt(f.photos)+t(' 张补采候选| top-up candidates| 枚の追加候補')+'</p>':'')+
   list('current','正在处理|In progress|処理中')+list('recent','最近结束|Latest results|直近の結果')+list('queued','接下来|Up next|次の処理')+
   (measured&&number(f.calls)?'<h4>'+t('模型调用次数 · 24 小时|Model calls · 24 h|モデル呼び出し回数 · 24時間')+'</h4><b>'+fmt(f.calls)+'</b>':'')+
   (number(f.tokens)?'<h4>'+t('已记录的输入与输出 Token · 24 小时|Recorded input and output tokens · 24 h|記録済みの入出力トークン · 24時間')+'</h4><b>'+fmt(f.tokens)+'</b>'+
    (number(f.meteredCalls)?' <small> · '+fmt(f.meteredCalls)+' '+t(f.meteredCalls===1?'次调用|call|回の呼び出し':'次调用|calls|回の呼び出し')+'</small>':''):'');
}
function workflowView(s){
 const w=s.workflows,m=s.data.model||{};
 if(!w)return '<p>'+t(states.missing)+'</p>';
 const alerts=[],keys=Object.keys(flowNames).filter(k=>w[k]);
 for(const k of keys){
   const f=w[k];
   if(f.dailyPartial)alerts.push(t("日常采集部分完成|Daily collection partial|日次収集は一部完了"));
   else if(f.dailyFailed)alerts.push(t('校园图片日常批次失败|Daily photo run failed|写真の日次処理失敗'));
   if(f.publishErrors||f.publishAt&&Date.now()/1000-f.publishAt>600)alerts.push(t('图片发布异常|Photo publishing needs attention|写真公開を確認'));
   if(['backoff','stopped','missing','stale','unconnected'].includes(f.state))alerts.push(t(flowNames[k])+' · '+t(flowState[f.state]));
   if(f.failed&&k!=='discovery')alerts.push(t(flowNames[k])+' '+fmt(f.failed)+t(' 项异常| issues| 件要確認'));
 }
 const delta=number(m.h1)&&m.h2>0?((m.h1/m.h2-1)*100).toFixed(1)+'%':'—';
 const heat=(bins)=>!bins||!number(s.window?.start)?'—':'<span class="heat">'+bins.map((v,i)=>{
   const label=date(s.window.start+i*3600).slice(5,13)+':00 · '+value(v);
   return '<i title="'+label+'" aria-label="'+label+'" class="l'+(v?Math.ceil(Math.sqrt(v/Math.max(...bins))*4):0)+'"></i>';
 }).join('')+'</span>';
 return '<section id="flows">'+
 (alerts.length?'<div class="notice">'+alerts.map(a=>'<span>'+a+'</span>').join('')+'</div>':'')+
 '<div class="kpis">'+pair('今日共享 Token|Shared tokens today|本日の共有 Token',value(m.d0))+
 pair('上一完整小时 Token|Last full hour · tokens|直前の1時間 Token',value(m.h1))+
 pair('较前一小时|Hourly change|前時比',delta)+pair('运行中的工作流|Running workflows|実行中のフロー',fmt(keys.filter(k=>w[k].state==='running').length)+' / '+keys.length)+'</div>'+
 '<div class="monitor"><div class="overview">'+row('<h3>'+t('Agent 工作流|Agent workflows|Agent ワークフロー')+'</h3>','<a href="https://api.unirank.net/api/v1/operations" target="_blank" rel="noopener">API ↗</a>')+
 '<div class="flowline titles"><span>'+t('工作流|Workflow|処理')+'</span><span>'+t('状态|State|状態')+'</span><span>'+t('执行 / 排队|Live / Queue|実行 / 待ち')+'</span><span>Token · 24 h</span><span>'+t('每小时结束数|Hourly results|毎時の終了数')+'</span></div>'+
 keys.map(k=>{
   const f=w[k],tone=f.state==='running'?'on':['backoff','attention','stopped','missing','stale'].includes(f.state)?'issue':'';
   return '<button class="flowline" data-flow="'+k+'" aria-controls="detail" aria-pressed="'+(chosen===k)+'"><b>'+t(flowNames[k])+'</b><span class="'+tone+'">'+t(flowState[f.state]||states.missing)+'</span><span>'+value(f.active)+' / '+value(f.backlog)+'</span><span>'+value(f.tokens)+'</span><span>'+heat(f.hours)+'</span></button>';
 }).join('')+'<p>'+t('选择一行查看任务。色块从左到右为近 24 个整点时段，含本小时。颜色越深，该工作流结束的任务越多。横线表示无数据。|Select a row. Darker cells mean more results within that workflow across 24 hourly bins, including this hour. A dash means unavailable.|行を選択。濃い色ほど各処理の終了数が多く、右端は進行中の時間帯です。横線は未集計です。')+'</p></div>'+
 '<aside id="detail" tabindex="-1">'+flowDetail(chosen,w[chosen])+'</aside></div></section>';
}
main.addEventListener('click',event=>{
 const b=event.target.closest('[data-flow]');
 if(!b)return;
 chosen=b.dataset.flow;
 main.querySelectorAll('[data-flow]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
 const detail=document.querySelector('#detail');
 detail.innerHTML=flowDetail(chosen,snapshot.workflows[chosen]);
 if(matchMedia('(max-width: 960px)').matches)detail.focus();
});

function render(){
  const focusKey=document.activeElement?.dataset.flow;
  document.documentElement.lang=['zh-CN','en','ja'][select.value];
  document.title=t(title)+' · UniRank';
  const d=snapshot?.data;
  indicator.className=d?'':'warn';
  indicator.textContent=t(d?'已连接|Connected|接続中':'连接中断|Offline|接続切れ');
  const intro=row('<h1>'+t(title)+'</h1>','<time>'+t('北京时间|Beijing time|北京時間')+' · '+
    (d?date(snapshot.time)+' · ':'')+t('每 30 秒刷新|Refresh every 30s|30秒ごとに更新')+'</time>');
  if(!d){main.innerHTML=intro+'<h2>'+t(states.missing)+'</h2>';return}
  const get=k=>d[k]||{state:'missing'};
  const model=get('model'),disc=get('discovery'),tr=get('translation');
  const dispatch=number(snapshot.workflows?.discovery?.coverageAt);
  const services=['api','collector','translator','slots'].map(k=>{
    const x=get(k);
    return '<div><small>'+t(labels[k])+'</small>'+(k==='slots'&&x.state==='ok'?'<b>'+fmt(x.active)+' '+t('执行中|running|実行中')+'</b>':
      badge(x,x.state==='ok'?'运行中|Running|稼働中':null))+'</div>';
  });
  const activity=Object.keys(labels).filter(k=>number(get(k).last)).sort((a,b)=>get(b).last-get(a).last)
    .map(k=>'<div><time>'+date(get(k).last)+'</time><b>'+t(labels[k])+'</b>'+badge(get(k))+'</div>');
  main.innerHTML=intro+workflowView(snapshot)+
    '<div class="grid top"><section class="card lead">'+heading(labels.model,model)+
    (model.state==='ok'?'<small>'+t('今日 Token|Tokens today|本日 Token')+'</small><strong>'+fmt(model.d0)+'</strong><small>'+
      t('累计 Token|Total tokens|累計 Token')+'</small><b>'+fmt(model.total)+'</b>'+foot(start(model)+
      '<p>'+t('成功请求的输入与输出|Input and output of successful requests|成功したリクエストの入出力')+'</p>'):'')+
    '</section><section class="card">'+graph(model)+'</section></div>'+
    '<h2>'+t('内容与数据|Content & data|コンテンツとデータ')+'</h2><div class="grid">'+['news','photos','catalog'].map(k=>content(k,get(k))).join('')+'</div>'+
    '<h2>'+t('服务与批处理|Services & batches|サービスとバッチ処理')+'</h2><div class="band">'+services.join('')+'</div>'+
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
  if(focusKey)main.querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
  for(const bar of main.querySelectorAll('.bar')){
    const inspect=()=>main.querySelector('.chartInfo').textContent=bar.getAttribute('aria-label');
    bar.onfocus=bar.onmouseenter=bar.onclick=inspect;
  }
}

async function refresh(){
  try{
    const res=await fetch('https://api.unirank.net/api/v1/operations',
      {cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(10000)});
    if(!res.ok)throw Error();
    const result=await res.json();
    if(result.v!==1||!number(result.time)||!result.data)throw Error();
    snapshot=result;
  }catch{snapshot=null}
  render();
}
select.onchange=render;
refresh();
setInterval(refresh,30000);
