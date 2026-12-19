import assert from 'node:assert/strict';
import {CharacterPlayer} from '../static/player.js';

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
