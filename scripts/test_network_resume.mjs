// Directly test the browser's Range validation without real media or network.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
const source=readFileSync(resolve(process.argv[2],'static/speech-stream.js'));
const {SpeechStream}=await import('data:text/javascript;base64,'+source.toString('base64'));
globalThis.window={MediaSource:class {addEventListener(){}}};
const make=()=>new SpeechStream(assert.fail,()=>{},assert.fail);
// No enqueue() until the last segment. The old append-chain limiter
// would launch every remaining GET once the cached head was sampled.
for(const cutscene of [true,false]){
  globalThis.location={port:'8444',search:'',href:'https://fixture:8444/v2/'};
  const s=make(),seen=[];
  globalThis.fetch=async url=>{
    seen.push(url.pathname);
    return new Response('abcd',{headers:{ETag:'"one"','Content-Length':'4'}});
  };
  for(let n=1;n<=6;n++)s.request({role:n===1?'head':'continuation',
    url:'/part'+n,cutscene,segment_count:6,sequence:n});
  const tick=()=>new Promise(resolve=>setImmediate(resolve));
  await tick();
  assert.equal(seen.length,cutscene?2:1);
  s.releaseSample();
  await tick();
  assert.deepEqual(seen,['/part1','/part2']);
  s.requests.get(1).releaseSlot();
  await tick();
  assert.equal(seen.length,cutscene?2:3);
  s.requests.get(2).releaseSlot();
  await tick();
  assert.equal(seen.length,cutscene?3:4);
  s.cancel();
  await tick();
  assert.equal(seen.length,cutscene?3:4);
}
console.log('PASS bounded prefetch before any enqueue, directed and normal, cancel pending slots');
for(const [port,n,search,expected] of [['8444',39,'',true],['8870',39,'',false],
  ['8444',4,'',false],['8444',39,'?mediaPace=0',false]]){
  globalThis.location={port,search,href:'https://fixture:'+port+'/v2/'};
  const stream=make();
  let seen;
  globalThis.fetch=async(url,opt)=>{
    seen=String(url);
    return new Response('abcd',{headers:{ETag:'"one"','Content-Length':'4'}});
  };
  stream.request({role:'head',url:'/test',segment_count:n,sequence:1});
  await stream.requests.get(1).response;
  assert.equal(new URL(seen).searchParams.has('pace'),expected);
  stream.cancel();
}
for(const [status,tag,range,ok] of [[206,'"one"','bytes 4-7/8',true],
  [200,'"one"','bytes 4-7/8',false],[206,'"one"','bytes 3-7/8',false],
  [206,'"two"','bytes 4-7/8',false],[416,'"one"','bytes */8',false]]){
  const stream=make();
  globalThis.fetch=async(url,opt)=>{
    assert.equal(opt.headers.Range,'bytes=4-');
    assert.equal(opt.headers['If-Range'],'"one"');
    return new Response('abcd',{status,headers:{ETag:tag,'Content-Range':range,'Content-Length':'4'}});
  };
  const response=await stream.openPart('/test',4,'"one"',{total:8});
  assert.equal(!!response.body,ok);
  stream.cancel();
}
const stream=make();
globalThis.fetch=(url,opt)=>new Promise((resolve,reject)=>{
  opt.signal.addEventListener('abort',()=>reject(Error('cancelled')),{once:true});
});
const pending=stream.openPart('/test',4,'"one"',{total:8});
stream.cancel();
assert.equal((await pending).error,'cancelled');
console.log('PASS public pace selection, bypass, strong ETag, byte offsets, stripped Range, 416 and cancellation');
if(SpeechStream.prototype.waitForNetwork){
  Object.defineProperty(globalThis,'navigator',{value:{onLine:false},configurable:true});
  Object.setPrototypeOf(window,new EventTarget());
  for(const cancel of [false,true]){
    const offline=make();
    offline.buffer={};
    let finished=false;
    const waiting=offline.waitForNetwork().then(()=>{finished=true});
    await Promise.resolve();
    assert.equal(finished,false);
    if(cancel)offline.cancel();
    else window.dispatchEvent(new Event('online'));
    await waiting;
    assert.equal(finished,true);
    offline.cancel();
  }
  console.log('PASS offline retry waits for online or cancellation');
}
