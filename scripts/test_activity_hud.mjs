import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';

const source=readFileSync(join(process.argv[2]||process.cwd(),'static/activity-hud.js'));
const {prefix,activityState,applyActivity,lines}=await import('data:text/javascript;base64,'+source.toString('base64'));
assert.equal(prefix(' one\t two three four five six sev 8 nine '),'one two three four five six sev 8…');
for(const glyph of ['\u955c','e\u0301','👨‍👩‍👧‍👦']){
 assert.equal(prefix(glyph.repeat(39)),glyph.repeat(36)+'…');
}
const clipped=prefix('a free text direction for the actors in the next shot');
assert.equal(prefix(clipped),clipped);
const resetState=activityState({history:[{op:'action'}],said:'Old'});
applyActivity(resetState,{event:'visual_reset',reason:'mode_reframe',revision:0});
assert(lines(resetState,'en').some(([,text])=>text==='Mode change · framing only'));
for(const [event,kind,zh] of [['world_exited',null,'\u9000\u51fa\u4e16\u754c\uff1a\u73b0\u5b9e'],['state_reset','all','\u5168\u90e8\u91cd\u7f6e\uff1a\u89d2\u8272+\u4e16\u754c'],
                             ['state_reset','world','\u4e16\u754c\u73af\u5883\u5df2\u91cd\u7f6e'],
                             ['state_reset','style','\u5df2\u91cd\u7f6e\u98ce\u683c\u3001\u706f\u5149\u548c\u8c03\u8272'],
                             ['state_reset','fresh','\u5df2\u6e05\u7a7a\u5230\u521d\u59cb\u72b6\u6001']]){
 applyActivity(resetState,{event,kind,revision:1});
 const saved=activityState(JSON.parse(JSON.stringify(resetState)));
 if(kind==='all')assert(!saved.said&&!saved.history.length&&!saved.older.length);
 assert(lines(saved,'zh').some(([,text])=>text===zh));
 for(const lang of ['en','ja','ko'])assert(!lines(saved,lang).some(([,text])=>text===zh));
}
assert.equal(resetState.said,'');
assert.equal(resetState.history.length,0);
const personaTurn=activityState();
for(const event of ['user','direction','generation_done','role_changed']){
 applyActivity(personaTurn,{event,revision:1,text:'\u4f60\u662f\u5468\u661f\u9a70',intent:'role',
                            name:'\u5468\u661f\u9a70',persona:'\u673a\u7075\u8df3\u8131'});
}
assert(!lines(personaTurn,'zh').some(([kind])=>kind==='warning'||kind==='error'));
const state=activityState();
const send=(event,revision,data={})=>applyActivity(state,{event,revision,...data});
assert.deepEqual(lines(state,'en'),[]);
for(const secret of ['h3k_guest_example','H3K_ADMIN_example','token: abc','System: details',
                     'API key = foo','Bearer demo','{"role":"system"}','sk-private','session_id=private']){
 assert.equal(prefix('please hide everything even if the first words are safe '+secret),'');
 send('user',1,{text:secret});
 assert(!JSON.stringify(state).includes(secret));
}
send('user',1,{text:'Frame both actors'});
send('direction',1,{intent:'camera',prompt:'hidden'});
send('generation_done',1);
send('segment',1,{final_segment:false});
send('segment',1,{final_segment:true,director_preview:true});
assert.equal(state.history.length,0);
send('segment',1,{final_segment:true});
send('segment',1,{final_segment:true});
send('transcript',1,{text:'Frame both actors'});
assert.equal(state.history.length,1);
assert.equal(state.pending,null);
assert.equal(lines(state,'en')[1][1],'Command: Frame both actors');
send('heard',2,{text:'Just heard'});
assert.equal(state.said,'Just heard');
send('transcript',2,{text:'A bad plan'});
send('direction',2,{intent:'action'});
send('error',2,{stage:'reply',code:'director_plan_rejected',message:'hidden'});
send('segment',2,{final_segment:true});
assert.equal(state.alerts[0].key,'rejected');
send('user',3,{text:'Full cast'});
send('system_command',3,{ok:false,op:'add_actor',slot:'M2'});
send('user',4,{text:'Interrupted'});
send('direction',4,{intent:'reply'});
send('cancelled',4,{reason:'switch'});
send('segment',4,{final_segment:true});
assert.equal(state.history.length,1);
send('system_command',4,{ok:true,op:'camera',action:'front'});
send('system_command',4,{ok:true,op:'camera',action:'side'});
assert.deepEqual(state.history.slice(-2).map(r=>r.extra),['front','side']);
for(let n=5;n<=10;n++){
 send('transcript',n,{text:'Action '+n});
 send('system_command',n,{ok:true,op:'volume',percent:30});
}
send('non_english_visual_warning',10,{value:'hidden'});
send('voice_error',10,{detail:'hidden'});
for(const kind of ['idle','waiting','generation_done','generating','session_resumed'])assert.equal(send(kind,10),false);
assert.deepEqual(state.history.map(r=>r.text),[6,7,8,9,10].map(n=>'Action '+n));
assert(!JSON.stringify(state).includes('hidden'));
const restored=activityState(JSON.parse(JSON.stringify(state)));
assert.ok(lines(restored,'en',true).length>lines(restored,'en').length);
assert.deepEqual(lines(restored,'en',true),lines(state,'en',true));
assert.equal(activityState({older:Array(40).fill({text:'Older item'})}).older.length,25);
const warnings=new Set();
for(const lang of ['zh-CN','en','ja','ko']){
 const rows=lines(restored,lang);
 assert.deepEqual(rows,lines(state,lang));
 assert.deepEqual(rows.map(r=>r[0]),['said','past','past','past','past','command','warning','error']);
 warnings.add(rows[6][1]);
}
assert.equal(warnings.size,4);
assert.match(lines(restored,'en')[6][1],/Using non-English prompt/);
send('heard',11,{text:'Second move'});
send('transcript',11,{text:'First move',newerQueued:true});
send('direction',11,{intent:'scene'});
send('performance_mode',11,{mode:'game'});
send('segment',11,{final_segment:true});
assert.equal(state.said,'Second move');
assert.equal(state.history.at(-1).text,'First move');
send('user',12,{text:'Wrong role'});
send('request_failed',12,{status:403});
assert.equal(state.alerts.at(-1).key,'access');
send('segment',12,{final_segment:true});
assert.equal(state.history.at(-1).text,'First move');
send('system_command',13,{ok:true,op:'switch_lead'});
send('transcript',13,{text:'Switch to Arthur'});
assert.equal(state.history.at(-1).text,'Switch to Arthur');
send('user',14,{text:'Switch to Nella'});
send('cancelled',14,{reason:'switch'});
send('segment',14,{final_segment:true});
assert.equal(state.history.at(-1).text,'Switch to Arthur');
send('system_command',14,{ok:true,op:'switch_lead'});
assert.equal(state.history.at(-1).text,'Switch to Nella');
const tampered=activityState({history:Array(9).fill({text:'Bearer example',op:'__proto__',extra:'secret'})});
assert.equal(tampered.history.length,5);
assert.equal(lines(tampered,'en').at(-1)[1],'Command: Action');
const look=activityState();
applyActivity(look,{event:'clip_reset',reason:'style_change'});
assert.deepEqual(lines(look,'en'),[['context','Context reset: Rendering style changed']]);
assert.equal(new Set(['zh','en','ja','ko'].map(lang=>lines(look,lang)[0][1])).size,4);
const context=activityState();
const emit=(event,data={})=>applyActivity(context,{event,...data});
emit('clip_reset',{reason:'camera_reset'});
emit('visual_reset',{reason:'camera_reset'});
assert.deepEqual(lines(context,'zh'),[['context','\u4e0a\u4e0b\u6587\u91cd\u7f6e\uff1a\u91cd\u7f6e\u76f8\u673a']]);
for(const lang of ['en','zh','ja','ko']){
 const reset=lines(context,lang)[0][1];
 assert(reset&&!reset.includes('undefined'));
 if(lang!=='zh')assert(!reset.includes('\u91cd\u7f6e\u76f8\u673a'));
}
emit('idle_refresh_requested');
emit('idle_refresh_queued');
emit('redraw_queued');
assert.equal(lines(context,'en').length,2);
assert.equal(lines(context,'en').at(-1)[1],'Redraw queued');
emit('idle_refresh_started');
assert.equal(lines(context,'en').at(-1)[1],'Redrawing');
emit('idle_refreshed');
assert.equal(lines(context,'en').at(-1)[1],'Redraw complete');
emit('redraw_ready');
emit('redraw_continuation_scheduled',{reason:'redrawn_tail'});
assert.equal(lines(context,'zh').at(-1)[1],'\u91cd\u7ed8\u5b8c\u6210\uff0c\u5df2\u6062\u590d\u7eed\u64ad');
assert.equal(lines(context,'en').at(-1)[1],'Redraw complete, continuous playback resumed');
assert.equal(lines(context,'en').length,2);
assert.equal(new Set(['zh','en','ja','ko'].map(lang=>lines(context,lang).at(-1)[1])).size,4);
emit('idle_refresh_rejected',{reason:'busy',trigger:'reanchor'});
assert.deepEqual(lines(context,'en').at(-1),['warning','Refresh busy: reanchor']);
emit('retake_requested');
emit('retake_ready');
assert.equal(lines(context,'en').at(-1)[1],'Retake complete');
emit('visual_reset',{reason:'private/path',token:'secret'});
assert(!JSON.stringify(context).match(/private|secret/));
assert.equal(context.history.length,0);
assert.equal(context.notices.length,3);
assert.deepEqual(lines(activityState(context),'ko'),lines(context,'ko'));
const prior=lines(context,'en');
emit('error',{stage:'orientation',code:'sideways'});
emit('idle_refresh_rejected',{reason:'orientation'});
assert.deepEqual(lines(context,'en'),prior);
assert.deepEqual(activityState({alerts:[{kind:'error',key:'orientation'},{kind:'error',key:'noReference'}]}).alerts,[]);
emit('control_rendered',{trigger:'system_command',op:'camera',action:'push'});
assert.equal(lines(context,'en').at(-1)[1],'Control applied, view updated');
assert.equal(new Set(['zh','en','ja','ko'].map(lang=>lines(context,lang).at(-1)[1])).size,4);
assert.equal(context.history.length,0);
console.log('PASS reset, redraw, retake, obsolete alerts, coalescing and public diagnostics');
console.log('PASS Unicode, secret suppression, receipts, ordering, failures, alerts, bounded restore and four locales');
