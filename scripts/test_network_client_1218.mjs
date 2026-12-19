// Isolated control tests. The Chrome replay also covers real fetch and MSE.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
const read=file=>readFileSync(resolve(process.argv[2],'static',file),'utf8');
const app=read('app.js');
const api=app.slice(app.indexOf('async function api('),app.indexOf('function restoreTurns('));
const url='/api/sessions/012345abcdef/played/534';
for(const action of ['same','newRevision','hangup','replace','reattach','otherApi']){
  const attempts=[],reconnects=[],timers=[];
  const run=Function('rawApi','mark','failConnection','setTimeout',
    "let revision=1,callEpoch=2,attachment='a',sid='012345abcdef',ended=false;\n"+api+
    "return {api,newRevision(){revision++},hangup(){ended=true},replace(){sid='abcdef123456'},reattach(){attachment='b'}};"
  )(async path=>{
    attempts.push(path);
    if(attempts.length===1)throw Object.assign(Error('timeout'),{network:true});
    return {ok:true};
  },()=>{},e=>reconnects.push(e),(f,ms)=>{timers.push(ms);run[action]?.();f()});
  if(action==='otherApi'){
    await assert.rejects(run.api('/api/sessions/012345abcdef/messages',{}));
    assert.deepEqual(reconnects,['http']);
    continue;
  }
  await run.api(url,{});
  assert.deepEqual(timers,[500]);
  assert.equal(attempts.length,action==='same'?2:1);
  assert.deepEqual(reconnects,[]);
}
console.log('PASS receipt timeout, superseded revision, hangup, replaced session, reattach and other HTTP errors');
const moduleText=read('player.js').replace(/^import .*;/,'');
const {CharacterPlayer}=await import('data:text/javascript;base64,'+Buffer.from(moduleText).toString('base64'));
const p=Object.assign(Object.create(CharacterPlayer.prototype),{pool:new Map(),speechDownloads:new Map(),emit:()=>{}});
const pending=[];
globalThis.fetch=(url,{signal})=>new Promise((resolve,reject)=>{
  pending.push({url,signal,resolve});
  signal.addEventListener('abort',()=>reject(Error('cancelled')),{once:true});
});
for(const sequence of [1,2,5,4,3,2])p.downloadSpeech({url:String(sequence),sequence});
const ready=[...p.speechDownloads.values()].map(t=>t.ready);
assert.deepEqual(pending.map(i=>i.url),['1','2']);
pending[0].resolve(new Response('data'));
assert.equal((await ready[0]).size,4);
assert.deepEqual(pending.map(i=>i.url),['1','2','3']);
p.cancelSpeechDownloads();
assert.deepEqual(await Promise.all(ready.slice(1)),[null,null,null,null]);
assert.equal(p.speechDownloads.size,0);
assert.ok(pending[1].signal.aborted&&pending[2].signal.aborted);
assert.equal(pending.length,3);
console.log('PASS two active blob downloads, closest pending first, dedup and cancel including queued tickets');
