import assert from 'node:assert/strict';
import {CharacterPlayer} from '../static/player.js';

{
  const p=Object.create(CharacterPlayer.prototype);
  const video=(t,end)=>({currentTime:t,buffered:{length:1,start:()=>0,end:()=>end}});
  p.current={state:'speech',item:{duration:5},entry:{video:video(3,5)}};
  p.queue=[{url:'next',duration:5},{url:'later',duration:5}];
  p.pool=new Map([['later',{video:video(0,5)}]]);
  assert.equal(p.bufferedSeconds(),2,'an approved but missing successor is a hole');
  p.pool.set('next',{video:video(0,.5)});
  assert.equal(p.bufferedSeconds(),2.5,'count only bytes buffered contiguously');
  p.current.entry.video=video(3,3.5);
  assert.equal(p.bufferedSeconds(),.5,'future clips cannot bridge the missing tail');
}

const events=[];
const player=Object.create(CharacterPlayer.prototype);
Object.assign(player,{revision:3,queue:[{sequence:2,revision:3}],buffering:{item:2},
  current:null,state:'buffering',cancelPending(){this.cancelled=true;this.buffering=null},
  emit(name,data){events.push({name,...data})}});
const queued=player.queue;
player.beginRevision(3);
assert.equal(player.queue,queued,'late HTTP acknowledgement must preserve queue');
assert.deepEqual(player.buffering,{item:2},'late acknowledgement must preserve pending play');
assert.equal(player.cancelled,undefined);
await player.enqueue({sequence:8,revision:2,url:'obsolete.mp4'});
assert.equal(events.at(-1).reason,'revision_mismatch');
assert.equal(events.at(-1).name,'enqueue_dropped');
player.beginRevision(4);
assert.equal(player.revision,4);
assert.equal(player.queue.length,0);
assert.equal(player.buffering,null);
player.queue=[{sequence:3,revision:4}];
player.beginRevision(4,{reset:true});
assert.equal(player.queue.length,0,'new session reset must still clear old media');
console.log('PASS: duplicate acknowledgement, stale enqueue telemetry, new revision and session reset');

{
  const calls=[];
  const p=Object.assign(Object.create(CharacterPlayer.prototype),{
    revision:2,lastSequence:1,queue:[{sequence:2}],progressive:true,
    performanceMode:'dialogue',directAudio:true,spareReady:true,liveDLSS:{nrOff:true},
    async preload(item){calls.push(item.sequence)}
  });
  const head={sequence:3,revision:2,role:'head',audio:'generate',event:'generating',raw_head:true,single_stream:true};
  p.prepareSegment(head);
  assert.deepEqual(calls,[],'the approved final sentence still owns the spare');
  p.queue.length=0;
  p.warmHead();
  p.warmHead();
  assert.deepEqual(calls,[3]);
  p.liveDLSS.nrOff=false;
  p.prepareSegment({...head,sequence:4});
  p.spareReady=false;
  p.prepareSegment({...head,sequence:5});
  p.discardUnpublished();
  p.spareReady=true;
  p.liveDLSS.nrOff=true;
  p.warmHead();
  assert.deepEqual(calls,[3],'do not override NR or revive a cancelled head');
}

const successor={sequence:6,revision:4,streamOffset:4}, fetched=[];
const video={currentTime:.5,buffered:{length:1,start:()=>0,end:()=>1}};
const current={item:{duration:4},entry:{video},nativeNext:successor};
player.queue=[successor];
player.prefetchNative=item=>fetched.push(item.sequence);
player.checkNativeSuccessor(current);
assert.equal(current.nativeNext,successor);
video.buffered={length:2,start:()=>0,end:()=>4};
player.checkNativeSuccessor(current);
assert.deepEqual(fetched,[],'never compete with the playing clip when there is a hole');
video.buffered.length=1;
video.currentTime=2.5;
player.checkNativeSuccessor(current);
assert.equal(current.nativeNext,null);
assert.deepEqual(fetched,[],'prefer Range playback after a slow head');
video.currentTime=1;
current.nativeNext=successor;
player.checkNativeSuccessor(current);
assert.deepEqual(fetched,[6]);
assert.equal(current.nativeNext,null);
current.nativeNext=successor;
player.queue=[];
player.checkNativeSuccessor(current);
assert.deepEqual(fetched,[6],'do not revive a cancelled request');
console.log('PASS native fallback respects the visible clip, slow links and cancellation');

// Freeze just short of a join without creating a buffered hole. Only a
// continuously visible, playing, fully appended clock can force recovery.
globalThis.document={hidden:false};
function frozenPlayer({final=false,reported=false}={}){
  const p=Object.create(CharacterPlayer.prototype);
  const video={currentTime:4.95,buffered:{length:1,start:()=>0,end:()=>final?5:10}};
  const item={sequence:3,revision:8,streamOffset:0,duration:5,final_segment:final};
  const successor={sequence:4,revision:8,streamOffset:5,duration:5};
  const stream={completed:final?3:4,source:{}};
  const entry={video,item,stream,stall:reported?{time:video.currentTime,waiting:true}:null};
  const current={item,entry,state:'speech'};
  const recoveries=[];
  Object.assign(p,{current,revision:8,speechStream:stream,queue:final?[]:[successor],
    recoverStream(reason,info){recoveries.push(info)},emit:assert.fail});
  const tick=(start,end)=>{for(let t=start;t<=end;t+=100)p.checkStreamProgress(t)};
  return {p,video,entry,stream,current,recoveries,tick};
}
for(const final of [true,false])for(const reported of [true,false]){
  const {tick,recoveries}=frozenPlayer({final,reported});
  tick(0,1400);
  assert.equal(recoveries.length,0);
  tick(1500,1500);
  assert.equal(recoveries.length,1);
  assert.equal(recoveries[0].trigger,reported?'waiting':'clock');
  assert.equal(recoveries[0].affected,final?3:4);
  assert.equal(recoveries[0].stall_ms,1500);
}
for(const pause of [
  x=>x.video.paused=true, x=>x.video.seeking=true, x=>x.video.ended=true,
  x=>x.current.held=true, x=>x.current.ended=true, x=>x.p.disconnected=true,
  x=>x.p.switching=true, x=>x.p.stopped=true, x=>x.p.revision++,
  x=>x.p.queue[0].revision++, x=>x.stream.completed=3, x=>x.p.queue=[],
  x=>x.p.speechStream=null, x=>{x.entry.node={};x.p.audio={state:'suspended'}},
  ()=>document.hidden=true
]){
  const x=frozenPlayer();
  pause(x);
  x.tick(0,3500);
  document.hidden=false;
  assert.deepEqual(x.recoveries,[],String(pause));
}
{
  const {tick,video,recoveries}=frozenPlayer();
  tick(0,1200);
  tick(3000,4300);
  video.currentTime+=.03;
  tick(4400,5800);
  assert.deepEqual(recoveries,[],'a long scheduling gap or actual progress restarts the grace period');
}
{
  const {tick,stream,recoveries}=frozenPlayer();
  stream.completed=3;
  tick(0,3300);
  stream.completed=4;
  tick(3400,4800);
  assert.deepEqual(recoveries,[]);
  tick(4900,4900);
  assert.equal(recoveries.length,1);
}
console.log('PASS stalled joins, final tails, missing waiting events, progress and ineligible players');

function tailPlayer(){
 const x=frozenPlayer({final:true});
 x.log=[];
 x.p.emit=(type,d)=>x.log.push({type,...d});
 x.p.state='speech';
 x.p.pool=new Map();
 x.p.speechDownloads=new Map();
 x.p.play=assert.fail;
 x.p.preload=async()=>{};
 x.stream.recent=new Map();
 x.stream.playable=3;
 x.stream.cancel=()=>{x.stream.cancelled=true};
 x.video.pause=()=>{x.video.paused=true};
 x.video.removeAttribute=x.video.load=x.video.remove=()=>{};
 return x;
}
{
 const {p,video,stream,current,log,tick,recoveries}=tailPlayer();
 p.beginRevision(9,{gameTail:3});
 p.beginRevision(9);
 assert.equal(log[0].game_tail,3);
 assert.equal(current.item.revision,8);
 assert.equal(p.ownsPlayout(current.item),true);
 assert.equal(stream.cancelled,undefined);
 assert.equal(stream.sealed,3);
 await p.enqueue({revision:9,sequence:4,url:'next.mp4',final_segment:true});
 assert.deepEqual(p.queue.map(x=>x.sequence),[4]);
 assert.equal(video.paused,undefined);
 assert.equal(log.some(e=>e.type==='speech_end'||e.type==='speech_cancelled'),false);
 tick(0,1500);
 assert.equal(recoveries.length,1,'the outgoing clip retains its stalled-clock monitor');
 video.currentTime=5;
 video.ended=true;
 p.hold();
 assert.deepEqual(log.filter(e=>e.type==='speech_end').map(e=>[e.sequence,e.revision,e.media_time]),[[3,8,5]]);
 assert.equal(log.some(e=>e.type==='speech_cancelled'),false);
}
for(const [next,options,change] of [
 [9,{gameTail:2}], [10,{gameTail:3}], [9,{gameTail:3,reset:true}], [9,{}],
 [9,{gameTail:3},x=>x.current.item.final_segment=false],
 [9,{gameTail:3},x=>x.stream.completed=2],
 [9,{gameTail:3},x=>x.p.queue=[{sequence:4,revision:8}]]
]){
 const x=tailPlayer();
 change?.(x);
 x.p.beginRevision(next,options);
 assert.equal(x.stream.cancelled,true);
 assert.equal(x.log.filter(e=>e.type==='speech_cancelled').length,1);
}
{
 const {p,video,log}=tailPlayer();
 p.beginRevision(9,{gameTail:3});
 video.currentTime=2.75;
 await p.enqueue({revision:9,sequence:4,url:'next.mp4',final_segment:true});
 p.setDisconnected(true);
 const saved=p.interrupted;
 assert.deepEqual(saved.items.map(e=>[e.sequence,e.revision,e.startAt]),[[3,8,2.75],[4,9,undefined]]);
 assert.ok(saved.items.every(e=>p.ownsPlayout(e)));
 p.play=item=>assert.equal(item.startAt,2.75);
 p.setDisconnected(false);
 assert.equal(log.filter(e=>e.type==='speech_resumed').length,1);
 p.beginRevision(10);
 assert.ok(!p.ownsPlayout(saved.items[0]));
}
for(const gameTail of [2,3]){
 const {p,video}=tailPlayer();
 video.currentTime=1.875;
 p.setDisconnected(true);
 p.beginRevision(9,{gameTail});
 const starts=[];
 p.play=item=>starts.push([item.sequence,item.revision,item.startAt,p.ownsPlayout(item)]);
 p.setDisconnected(false);
 assert.deepEqual(starts,gameTail===3?[[3,8,1.875,true]]:[]);
}
console.log('PASS natural game tails, successor queue, revision fences, stalled clock and reconnect');
