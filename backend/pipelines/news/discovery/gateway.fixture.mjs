import { randomUUID } from 'node:crypto';
import { createServer } from 'node:http';
import { once } from 'node:events';
import { runModel } from '../../../harness/client.mjs';
import { newsModel } from '../../../agents/news/model.mjs';
import { modelQueue } from '../translate.mjs';

export async function gateway(t,root,dbPath,answers) {
  const posts = [];
  const server = createServer(async (req,res)=>{
    let body = '';
    for await (const chunk of req) body+=chunk;
    const request = JSON.parse(body);
    posts.push(request);
    const id = randomUUID();
    const value = answers[posts.length-1];
    if (value===null) return res.destroy();
    res.writeHead(200,{'Content-Type':'text/event-stream','x-oneapi-request-id':id});
    const common = {id,created:1,model:'qwen4-35b-a3b',object:'chat.completion.chunk'};
    for (const chunk of [
      {choices:[{index:0,delta:{role:'assistant',content:JSON.stringify(value)},finish_reason:null}]},
      {choices:[{index:0,delta:{},finish_reason:'stop'}]},
      {choices:[],usage:{prompt_tokens:10,completion_tokens:4,total_tokens:14}},
    ]) res.write('data: '+JSON.stringify({...common,...chunk})+'\n\n');
    res.end('data: [DONE]\n\n');
  });
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  server.unref();
  t.after(()=>server.close());
  const options = {python:process.env.UNIRANK_HARNESS_PYTHON || 'python',root,dbPath,
    loopback:'http://127.0.0.1:'+server.address().port+'/v1'};
  const lanes = modelQueue(newsModel(options),async()=>{},()=>{});
  const settle = async (key,requestId) => {
    const records = [requestId+'|2|10|4|7|1|ok'];
    await runModel({key,records},{...options,action:'settle'});
  };
  return {posts,options,lanes,settle};
}
