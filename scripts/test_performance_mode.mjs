// Exercise both client entry points and the shared toggle without a running service.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {spawnSync} from 'node:child_process';
const read=name=>readFileSync(new URL('../static/'+name,import.meta.url),'utf8');
for(const name of ['index.html','v2.html']){
 const html=read(name);
 assert.equal(html.match(/id="performanceMode"/g)?.length,1);
 assert.match(html,/<div class="identity">\s*<button id="performanceMode" type="button" disabled aria-live="polite">[^<]+<\/button>\s*<strong id="roleName">/);
 assert.doesNotMatch(html.match(/<form id="chat">.*?<\/form>/s)[0],/performanceMode/);
 const js=name==='index.html'?read('app.js'):html.split('<script type="module">')[1].split('</script>')[0];
 const check=spawnSync(process.execPath,['--input-type=module','--check'],{input:js,encoding:'utf8'});
 assert.equal(check.status,0,check.stderr);
 assert.ok(js.includes('showMode(s.performance_mode)'));
 assert.ok(js.includes("d.event==='performance_mode'"));
 assert.ok(js.includes("d.control==='performance_mode'"));
}
const button={dataset:{}};
globalThis.document={getElementById:id=>id==='performanceMode'?button:null};
globalThis.window={callUI:{label:(node,zh,en)=>node.textContent=en}};
const {installPerformanceMode,GameVoice}=await import('../static/performance.js');
const calls=[];
const transitions=[];
const show=installPerformanceMode(()=>'test',async path=>{
 calls.push(path);
 return {mode:path.split('=')[1]};
},assert.fail,mode=>transitions.push(mode));
show('dialogue');
assert.equal(button.textContent,'Dialogue');
assert.equal(button.disabled,false);
await button.onclick();
assert.equal(button.textContent,'Director');
await button.onclick();
assert.equal(button.textContent,'Game');
show('game');
await button.onclick();
assert.equal(button.textContent,'Dialogue');
assert.deepEqual(calls,['director','game','dialogue'].map(mode=>'/api/sessions/test/performance-mode?mode='+mode));
assert.deepEqual(transitions,['dialogue','director','game','dialogue']);

const badge={setAttribute(){},removeAttribute(key){delete this[key]}};
document.createElement=()=>badge;
document.getElementById=id=>id==='chat'?{prepend:node=>assert.equal(node,badge)}:null;
globalThis.WebSocket={OPEN:1};
const input=new GameVoice(),sent=[];
const socket={readyState:1,send:value=>sent.push(JSON.parse(value))};
const current={state:'speech',item:{sequence:16},entry:{}};
assert.equal(input.mode('director'),false);
input.observe(socket,3,current,null);
assert.equal(sent.length,0);
assert.ok(input.mode('game'));
assert.equal(input.mode('game'),false);
input.observe(socket,4,current,null);
input.observe(socket,4,current,null);
current.item.sequence++;
current.entry.stream={};
input.observe(socket,4,current,null);
input.display({game:'queued',queued:2,heard:'Open the gate.'});
assert.equal(badge.textContent,'Queued · 2');
assert.equal(badge.title,'Open the gate.');
assert.equal(badge.hidden,false);
current.held=true;
input.observe(socket,4,current,null);
input.observe(socket,5,current,null);
assert.deepEqual(sent,[
 {game_clip:16,epoch:4,wait_for_end:false},
 {game_clip:17,epoch:4,wait_for_end:true},
 {game_clip:0,epoch:4,wait_for_end:false},
 {game_clip:0,epoch:5,wait_for_end:false}
]);
assert.ok(input.mode('dialogue'));
assert.equal(badge.hidden,true);
assert.equal(badge.title,undefined);

// Only a fully appended, contiguous final MSE clip can release a render.
input.mode('game');
const tail={state:'speech',item:{sequence:22,final_segment:true,streamOffset:10,duration:5},
 entry:{stream:{completed:22,playable:22,source:{readyState:'ended'}},
 video:{readyState:4,currentTime:10.1,buffered:{length:1,start:()=>6,end:()=>15}}}};
for(const change of [
 x=>x.item.final_segment=false, x=>x.entry.stream.completed=21, x=>x.entry.stream.playable=21,
 x=>x.entry.stream.source.readyState='open', x=>x.entry.stream.cancelled=true,
 x=>x.entry.stream.sealed=22, x=>x.entry.video.readyState=2,
 x=>x.entry.video.seeking=true, x=>x.entry.video.paused=true, x=>x.entry.video.error={},
 x=>x.entry.video.ended=true, x=>x.entry.video.buffered={length:0},
 x=>x.entry.video.buffered={length:2,start:()=>11,end:()=>15},
 x=>x.entry.video.buffered={length:1,start:()=>5,end:()=>14.8}
]){
 const x={item:{...tail.item},entry:{video:{...tail.entry.video},
     stream:{...tail.entry.stream,source:{readyState:'ended'}}}};
 change(x);
 assert.equal(input.bufferedTail(x),false,String(change));
}
input.observe(socket,6,tail,{});
assert.equal(sent.at(-1).tail_ready,undefined);
input.observe(socket,6,tail,{continuous:true,last:22,released:false});
assert.equal(sent.at(-1).tail_ready,undefined);
const count=sent.length;
input.observe(socket,6,tail,{continuous:true,last:22,released:true});
input.observe(socket,6,tail,null);
input.observe(socket,6,tail,null);
assert.equal(sent.length,count+1);
assert.deepEqual(sent.at(-1),{game_clip:22,epoch:6,wait_for_end:true,tail_ready:true});
tail.entry.video.paused=true;
input.observe(socket,6,tail,null);
assert.deepEqual(sent.at(-1),{game_clip:22,epoch:6,wait_for_end:true});
console.log('PASS mode controls and contiguous final segment handshake in one microphone epoch');
