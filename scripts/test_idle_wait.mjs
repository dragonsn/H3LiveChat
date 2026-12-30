// Offline player simulation. No browser session, network, media or GPU.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source = name => readFileSync(new URL('../static/'+name, import.meta.url),'utf8');
const code = source('player.js').replace(/^import .*$/m,'').replace('export class','class');
const Player = new Function(code+'\nreturn CharacterPlayer')();
globalThis.requestAnimationFrame = () => 1;

function fixture(item) {
  const events = [], scales = [];
  const video = {ended:true, currentTime:4, duration:4, pause(){}, async play(){this.ended=false}};
  const canvas = {width:384,height:672};
  const context = {drawImage(){},save(){},restore(){},beginPath(){},rect(){},clip(){},
                   translate(){},scale(x,y){scales.push(y)}};
  const p = Object.assign(Object.create(Player.prototype),{
    current:{item,entry:{item,video},state:item.sequence?'speech':'idle',held:true,heldAt:0},
    emit(name){events.push(name)}, character:'fixture', queue:[], listen:true,
    lastEndpoint:item.id||'speech:1',scene:canvas,sc:context,outCtx:context,
    captureBreath(current){return current.breath??={frame:canvas,start:0}},
    present(){return true}
  });
  return {p,video,events,scales};
}

for(const phase of ['listen','thinking','buffering']){
  const {p,events,scales}=fixture({sequence:1,dialogue_idle:true,shot_version:1});
  p.listen=false;
  p[phase]=true;
  await p.playIdle();
  for(let ms=100;ms<=30000;ms+=100)p.tick(ms);
  assert.equal(p.current.item.kind,'tail-breathe');
  assert.ok(new Set(scales).size>10,phase+' should animate during a 30s gap');
  assert.ok(!events.includes('world_wait_loop'));
}
for(const fields of [{world_shot:true},{scene_shot:true},{dialogue_idle:false}]){
  const {p,events,scales}=fixture({sequence:1,...fields});
  await p.playIdle();
  p.tick(200);p.tick(400);
  assert.deepEqual(events.filter(x=>x==='world_wait_loop'),['world_wait_loop']);
  assert.equal(scales.length,0);
}
const silent={kind:'h3idle',id:'a',character:'fixture',audible:false,dialogue_idle:true,
              continuous:true,shot_version:1};
for(const listen of [false,true]){
  const {p,video,events}=fixture(silent);
  p.listen=listen;
  await p.playIdle();
  assert.equal(video.currentTime,0);
  assert.equal(p.lastEndpoint,'a');
  assert.deepEqual(events,['idle_rewind']);
  p.dynamicIdle={...silent,id:'b',parent:'a'};
  let next;
  p.play=item=>{next=item};
  p.tick(500);
  assert.equal(next.id,'b');
}
{
  const {p,video,scales}=fixture(silent);
  video.play=async()=>{throw Error('decode failure')};
  await p.playIdle();
  p.tick(100);p.tick(300);
  assert.ok(scales.length>0);
  assert.equal(p.current.item.kind,'tail-breathe');
}
{
  const {p,scales}=fixture(silent);
  await p.playIdle();
  p.tick(100);p.tick(1100);p.tick(1200);
  assert.equal(p.current.item.kind,'tail-breathe');
  assert.ok(scales.length>0);
}
for(const file of ['app.js','v2.html']){
  const text=source(file);
  const {p,events,scales}=fixture({sequence:1,shot_version:1,final_segment:true});
  p.directorMode=true;
  p.assets={old:{character:'old',kind:'breathe'}};
  p.preload=()=>assert.fail('director prefetched stock idle media');
  await p.warmCharacter('old');
  p.dynamicIdle=silent;
  p.play=()=>assert.fail('director started an idle clip');
  await p.playIdle();
  p.playIdle=()=>assert.fail('director scheduled an idle clip');
  for(let ms=100;ms<=15000;ms+=100)p.tick(ms);
  assert.ok(p.current.held);
  assert.equal(p.current.item.sequence,1);
  assert.equal(scales.length,0);
  assert.ok(!events.includes('clip_start'));
  const functions=['idleAllowed','requestIdle','prefetchIdle','screenEndpoint'].map(name=>{
    const start=text.indexOf('function '+name+'(');
    return (name==='requestIdle'?'async ':'')+text.slice(start,text.indexOf('\n}',start)+2);
  });
  const simulateDirector=new Function('player',`
    const idlePool=[],request=()=>{throw Error('unexpected idle request')},postIdle=request;
    ${functions.join('\n')}
    return async()=>[idleAllowed(),prefetchIdle(),await requestIdle('speech:1',1),screenEndpoint()];
  `);
  assert.deepEqual(await simulateDirector(p)(),[false,false,undefined,undefined]);
  const request=text.slice(text.indexOf('async function requestIdle('),text.indexOf('function onIdleJSON('));
  const calls=[];
  const simulate=new Function('postIdle',`
    const player={current:{item:{dialogue_idle:true},held:true,entry:{}},listen:true};
    const rolling=()=>true,mark=()=>{},idlePool=[],sid='s',revision=1,idleEpoch=1,idleIndex=0;
    const capturing=false,waiting=false,rendering=false;
    let idleProbeParent=null;
    function dropIdle(){idlePool.pop()}
    ${request}
    return async()=>{
      for(let i=0;i<120;i++)await requestIdle('speech:1',1);
      player.listen=false;
      await requestIdle('speech:1',1);
    }`);
  await simulate(async(t,body)=>{calls.push(body.cache_only);return null})();
  assert.deepEqual(calls,[true,false],file+' should resume normal prefetch after capture');
  const prefetch=text.slice(text.indexOf('function prefetchIdle()'),text.indexOf('setInterval(prefetchIdle'));
  const opening=new Function('replay',`
    const player={current:{item:{kind:'h3idle',dialogue_idle:true},replay},lastEndpoint:'a'};
    const idlePool=[],idleAllowed=()=>true,rendering=false,idleRetryAt=0,idleSilence=-20000;
    const requestIdle=parent=>parent;
    ${prefetch}
    return prefetchIdle();
  `);
  assert.equal(opening(false),undefined);
  assert.equal(opening(true),'a');
}
console.log('Dialogue fallback, replay, handoff, protected waits and both client probes passed.');
