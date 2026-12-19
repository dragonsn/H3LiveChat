import assert from 'node:assert/strict';
import {ConnectionState} from '../static/connection.js';
const marks=[];let attempts=0;
const c=new ConnectionState({
 recover:async()=>{if(++attempts<=2)throw Error('模拟服务暂不可用');c.update({events:'open',voice:'open'})},
 changed:()=>{},mark:(name,data)=>marks.push({name,...data})
});
assert.equal(await c.connect(),false);assert.equal(c.state.status,'recovering');
assert.equal(await c.connect(),false);assert.equal(c.state.attempt,2);
assert.equal(await c.connect(),true);assert.equal(c.state.attempt,0);assert.equal(c.timer,null);
assert.equal(c.state.status,'online');assert.equal(c.state.voice,'open');
assert.deepEqual(marks.filter(m=>m.name==='reconnect_scheduled').map(m=>m.delay_ms),[500,1000]);
c.stop();console.log('connection recovery and backoff: passed');
