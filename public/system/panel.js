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

function render(){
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
  const services=['api','collector','translator','slots'].map(k=>{
    const x=get(k);
    return '<div><small>'+t(labels[k])+'</small>'+(k==='slots'&&x.state==='ok'?'<b>'+fmt(x.active)+' '+t('执行中|running|実行中')+'</b>':
      badge(x,x.state==='ok'?'运行中|Running|稼働中':null))+'</div>';
  });
  const activity=Object.keys(labels).filter(k=>number(get(k).last)).sort((a,b)=>get(b).last-get(a).last)
    .map(k=>'<div><time>'+date(get(k).last)+'</time><b>'+t(labels[k])+'</b>'+badge(get(k))+'</div>');
  main.innerHTML=intro+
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
    (number(disc.tasks)?'<div class="split">'+pair('已巡检院校|Checked|確認済み',fmt(disc.tasks))+pair('活跃|Active|稼働中',fmt(disc.ok))+
      pair('隔离|Quarantined|隔離',fmt(disc.anomalies))+(number(disc.backlog)?pair('待巡检|Pending|未確認',fmt(disc.backlog)):'')+'</div><p>'+
      t('最近巡检|Last check|直近の確認')+' '+date(disc.heartbeat)+'</p>':'')+
    '</section><section class="card">'+heading(labels.translation,tr)+
    (tr.state==='ok'?'<div class="split">'+pair('今日译文|Today|本日',fmt(tr.today))+pair('累计译文|Total|累計',fmt(tr.total))+
      pair('待译标题|Titles pending|未翻訳の見出し',fmt(tr.backlog))+'</div>'+latest(tr):'')+'</section></div>'+
    '<h2>'+t('Agent 活动|Agent activity|エージェントの稼働状況')+'</h2><div class="grid">'+agentKeys.map(k=>agent(k,get(k))).join('')+'</div>'+
    '<p>'+t('成功率按当日已结束任务计算。心跳超过 120 秒标记为过期。|Success rate covers finished tasks today. Heartbeats expire after 120 seconds.|成功率は本日の終了タスクが対象です。心拍は120秒で期限切れになります。')+'</p>'+
    '<h2>'+t('最近成功记录|Latest successes|直近の成功記録')+'</h2><section class="card activity">'+(activity.join('')||t(states.missing))+'</section>';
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
