// node scripts/test_perf_sing_reserve.mjs <release>
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';

const js=readFileSync(resolve(process.argv[2],'static/speech-stream.js'));
const {SpeechStream}=await import('data:text/javascript;base64,'+js.toString('base64'));
globalThis.window={MediaSource:class {addEventListener(){}}};
globalThis.location={href:'http://localhost/'};
globalThis.fetch=async()=>new Promise(()=>{});
let now=0;
Object.defineProperty(globalThis,'performance',{value:{now:()=>now}});

function create(options={}){
  now=0;
  const marks=[];
  const stream=new SpeechStream(assert.fail,(_,mark)=>marks.push(mark),assert.fail);
  const head={role:'head',segment_index:1,sequence:101,url:'/1.mp4',segment_count:18,
    continuous_audio:true,adaptiveReserve:true,at:1000,...options};
  stream.request(head);
  const approve=(n,time,frames=119)=>{
    now=time;
    stream.enqueue({...head,sequence:100+n,segment_index:n,role:n===1?'head':'continuation',
      url:'/'+n+'.mp4',duration:frames/24,at:1006.07+time/1000});
  };
  approve(1,0);
  return {stream,marks,approve};
}
for(const opt of [{segment_count:8},{continuous_audio:false},{adaptiveReserve:false},
                  {cutscene:true},{at:undefined}]){
  const {stream}=create(opt);
  assert.equal(stream.forecast,undefined);
  stream.cancel();
}
{
  const {stream,marks,approve}=create();
  const near=(got,ms)=>assert.ok(Math.abs(got-ms)<1,got+' vs '+ms);
  near(stream.forecast,1100+17*(5650-119000/24));
  Object.assign(stream,{sampled:true,networkStart:1100,transfer:20});
  approve(2,5700);
  near(stream.forecast,1100+17*(5700-119000/24));
  near(marks.at(-1).extra_ms,stream.forecast-now);
  assert.equal(marks.at(-1).sequence,101);
  assert.equal(marks.at(-1).approved,2);
  approve(3,12700);
  assert.equal(stream.forecast,14000);
  assert.equal(marks.at(-1).extra_ms,1300);
  stream.networkStart=19100;
  stream.scheduleStart(103);
  assert.equal(marks.at(-1).extra_ms,6400);
  assert.equal(marks.at(-1).approved,undefined);
  stream.cancel();
  await stream.ready;
  assert.equal(stream.requests.size,0);
  assert.equal(stream.controller.signal.aborted,true);
  assert.equal(marks.length,3);
}
{
  const {stream,approve}=create();
  approve(2,4500);
  assert.equal(stream.forecast,1100);
  stream.start();
  approve(3,12500);
  assert.equal(stream.forecast,1100);
  stream.cancel();
}
{
  const {stream,approve}=create({compact_count:2});
  approve(2,5300,102);
  assert.ok(Math.abs(stream.forecast-(1100+17*(5300-119000/24)+34000/24))<1);
  stream.cancel();
}
console.log('PASS short, v1, cutscene, missing timing, measured intervals, cap, network, cancellation, compact and no re-arm');
