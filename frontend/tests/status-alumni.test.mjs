import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';

const panel = readFileSync(new URL('../public/system/panel.js', import.meta.url), 'utf8');
const scan = {state:'done', stage:'rank', completed:27, total:27, pools:27, official:10};

test('alumni ranking, batch outcomes and featured schools have distinct labels', () => {
  for (const [value, complete, featured] of [
    [0,'候选排序已完成','已展示学校'], [1,'Candidate ranking complete','Schools featured'], [2,'候補者の順位付け完了','掲載校数']
  ]) {
    const element = {value, addEventListener(){}, querySelectorAll(){return []}};
    const view = runInNewContext(panel + '\n(f)=>({overview:workflowView({data:{},workflows:{alumni:f}}),detail:flowDetail("alumni",f)})', {
      document:{querySelector:()=>element,documentElement:{}}, location:{hash:'#alumni'}, setInterval(){},
      matchMedia:()=>({matches:true,addEventListener(){}}), window:{addEventListener(){}},
      AbortSignal, fetch:()=>new Promise(()=>{})
    });
    const {overview, detail: offline} = view(scan);
    assert(!overview.includes('data-flow="alumni"'));
    assert(!overview.includes('data-flow="website"'));
    assert(!overview.includes('官网与多源采集'));
    assert.equal(offline.split(complete).length - 1, 1);
    assert(!offline.includes(featured));
    for (const stage of ['review','vision','compose','upload','publish']) {
      const batch = {stage,state:'running',completed:3,total:6,offline:scan};
      const pending = view(batch);
      assert(!pending.overview.includes('data-flow="alumni"') && !pending.detail.includes(featured));
      const {detail} = view({...batch,published:2});
      assert(detail.includes(featured));
      assert(detail.includes(complete) && detail.includes(featured) && detail.includes('max="27"'));
    }
  }
});
