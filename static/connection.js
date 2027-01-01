// One retry owner for transport failures across HTTP, SSE and voice.
export class ConnectionState {
  constructor({recover,changed,mark}) {
    this.recover=recover;this.changed=changed;this.mark=mark;
    this.state={status:'connecting',service:'unknown',events:'closed',voice:'off',microphone:'off',attempt:0};
    this.generation=0;this.failures=0;this.timer=null;this.running=null;this.stopped=false;this.noticePending=false;
  }
  update(change){Object.assign(this.state,change);this.changed({...this.state})}
  get httpRecovery(){
    return this.state.status==='recovering'&&this.state.service==='up';
  }
  failure(channel){
    if(this.stopped)return;
    this.failures++;
    this.noticePending=true;
    const change=channel==='voice'?{voice:'connecting'}:
      channel==='sse'&&this.httpRecovery?{events:'closed'}:{service:'down',events:'closed'};
    this.update({status:'recovering',...change});
    this.mark('connection_retry',{channel,attempt:this.state.attempt});
    if(!this.running)this.schedule();
  }
  schedule(){
    if(this.timer||this.stopped)return;
    const delay=Math.min(10000,500*2**Math.min(this.state.attempt,5));
    this.update({attempt:this.state.attempt+1});
    this.mark('reconnect_scheduled',{delay_ms:delay,attempt:this.state.attempt});
    this.timer=setTimeout(()=>{this.timer=null;this.connect()},delay);
  }
  connect(){
    if(this.running)return this.running;
    clearTimeout(this.timer);this.timer=null;this.stopped=false;
    const generation=this.generation,failures=this.failures;
    this.running=(async()=>{
      try {
        await this.recover();
        // A stream may have failed while another channel was still opening.
        // Let finally schedule the retry instead of clearing that failure.
        if(this.stopped||generation!==this.generation||this.failures!==failures)return false;
        const restored=this.noticePending;this.noticePending=false;
        this.update({status:'online',service:'up',attempt:0});
        this.mark(restored?'connection_restored':'connection_ready',{});
        if(restored)this.changed({...this.state},'会话已恢复');
        return true;
      } catch(e) {
        if(this.stopped||generation!==this.generation)return false;
        this.noticePending=true;
        this.update({status:'recovering'});
        this.mark('reconnect_failed',{reason:e.message});
        return false;
      } finally {
        if(generation===this.generation){
          this.running=null;
          if(this.state.status!=='online')this.schedule();
        }
      }
    })();
    return this.running;
  }
  stop(){this.generation++;this.running=null;this.noticePending=false;this.stopped=true;clearTimeout(this.timer);this.timer=null}
}

// A TCP connection can look OPEN long after its downstream path stopped.
// Repair just this stream while HTTP, the voice socket and the player work.
export class SessionEvents {
  constructor({receive,read,opened,failed,mark,now=()=>performance.now()}) {
    Object.assign(this,{receive,read,opened,failed,mark,now});
    this.source=null;
  }
  attach({id,cursor,published_sequence=0,revision}){
    this.close();
    this.id=id;
    this.cursor=cursor;
    // Sequences increase across revisions. Do not replay a pre-attach clip.
    this.sequence=published_sequence;
    this.sseRevision=revision;
    this.expected=null;
    this.reconnecting=false;
    this.backoff=500;
    this.retryAt=0;
  }
  expect(revision){
    if(revision>this.sseRevision)this.expected={revision,at:this.now()+2500};
  }
  get healthy(){
    return this.source?.readyState===EventSource.OPEN&&this.now()-this.lastSseAt<18000;
  }
  watch(){
    if(document.hidden||!this.source||this.opening)return;
    if(!this.healthy)this.repair('stale');
    else if(this.expected&&this.now()>=this.expected.at)this.repair('ack_gap');
    // The server pulses every 8 s, including during slow inference. Recover
    // a missing opening approval after one missed pulse, even if HTTP hung.
    else if(this.silentHead&&this.now()-this.lastSseAt>=9000)this.repair('opening_gap');
  }
  repair(reason){
    if(!this.source||this.opening||this.now()<this.retryAt)return;
    this.mark('sse_repair',{reason,after:this.cursor,silent_ms:this.now()-this.lastSseAt});
    this.expected=null;
    this.retryAt=this.now()+this.backoff;
    this.backoff=Math.min(10000,this.backoff*2);
    this.close();
    // Opening errors use ConnectionState's normal transport backoff.
    this.open().catch(()=>{});
  }
  close(){
    this.silentHead=null;
    const old=this.source;
    this.source=null;
    this.finishOpen?.();
    old?.close();
  }
  open(){
    if(this.opening)return this.opening;
    if(this.healthy)return Promise.resolve();
    this.close();
    const source=new EventSource('/api/sessions/'+this.id+'/events?after='+this.cursor);
    this.source=source;
    this.opening=new Promise((resolve,reject)=>{
      const finish=error=>{
        clearTimeout(timer);
        this.finishOpen=this.opening=null;
        if(error)reject(error);else resolve();
      };
      this.finishOpen=finish;
      const fail=message=>{
        if(this.source!==source)return;
        finish(Error(message));
        this.close();
        this.failed();
      };
      const timer=setTimeout(()=>fail('事件连接超时，正在自动恢复。'),8000);
      source.onerror=()=>fail('事件连接中断，正在自动恢复。');
      source.onopen=()=>{
        if(this.source!==source)return;
        finish();
        this.lastSseAt=this.now();
        this.opened();
        this.mark('sse_open',{session:this.id});
        if(this.reconnecting)this.refresh(source);
        this.reconnecting=true;
      };
      const traffic=()=>{
        this.lastSseAt=this.now();
        this.backoff=500;
      };
      source.addEventListener('heartbeat',()=>{
        if(this.source===source)traffic();
      });
      source.addEventListener('single_stream',e=>{
        if(this.source!==source)return;
        traffic();
        this.receive({event:'single_stream',...JSON.parse(e.data),settingsConnection:source},this.id,'sse');
      });
      source.onmessage=e=>{
        if(this.source!==source)return;
        traffic();
        let data;
        try{data=JSON.parse(e.data)}
        catch{this.mark('event_dropped',{reason:'invalid_json'});return}
        if(Number.isInteger(data.revision)){
          this.sseRevision=Math.max(this.sseRevision,data.revision);
          if(this.expected&&this.sseRevision>=this.expected.revision)this.expected=null;
        }
        this.deliver(data,Number(e.lastEventId||0),'sse');
      };
    });
    return this.opening;
  }
  deliver(item,cursor,origin,ready){
    if(cursor&&cursor<=this.cursor)return;
    const clip=item.event==='segment'||item.event==='generating';
    if(clip&&item.role==='continuation'&&item.segment_index>1&&item.sequence>this.sequence+1){
      // IDs can skip diagnostics, but a continuation follows its previous
      // approval. Keep the cursor until that gap is resolved. In particular,
      // do not reserve a later MSE download slot ahead of the missing clip.
      if(origin==='sse'&&item.revision===this.sseRevision&&!this.expected){
        if(this.refreshing!==this.source)this.repair('segment_gap');
        return;
      }
      // Even a valid replay cursor can be past an approval if some other
      // event made it through first. Pending files are in publication order.
      if(ready)for(const earlier of ready){
        if(earlier.sequence>=item.sequence)break;
        if(earlier.sequence>this.sequence)this.deliver(earlier,0,'snapshot');
      }
    }
    if(cursor)this.cursor=cursor;
    if(clip&&item.sequence<=this.sequence)return;
    if(this.silentHead&&(item.revision>this.silentHead.revision||
       item.event==='error'||item.event==='segment'&&item.sequence>=this.silentHead.sequence))this.silentHead=null;
    if(item.event==='generating'&&item.role==='head'&&item.audio==='none'&&
       item.segment_count===1&&!item.director_preview)this.silentHead={revision:item.revision,sequence:item.sequence};
    if(this.receive(item,this.id,origin)&&item.event==='segment')this.sequence=item.sequence;
  }
  snapshot(){
    return this.read(this.id,this.sequence,this.cursor);
  }
  async refresh(source){
    this.refreshing=source;
    try{
      while(this.source===source){
        const after=this.cursor;
        const snapshot=await this.snapshot();
        if(this.source!==source||snapshot.id!==this.id)return;
        this.reconcile(snapshot,true);
        if(!snapshot.more_updates||this.cursor<=after)return;
      }
    }catch(e){
      if(this.source===source)this.mark('snapshot_failed',{status:e.status||0});
    }finally{if(this.refreshing===source)this.refreshing=null}
  }
  reconcile(snapshot,reconnected=false){
    const source=this.source;
    if((!source&&!reconnected)||snapshot.id!==this.id)return;
    const ready=(snapshot.ready||[]).filter(item=>item.revision===snapshot.revision&&item.sequence>this.sequence);
    const updates=snapshot.updates||[];
    const missedError=updates.some(([cursor,item])=>cursor>this.cursor&&item.event==='error');
    const missedCast=updates.some(([cursor,item])=>cursor>this.cursor&&
      (item.event==='catalog_changed'||item.event==='temp_selected'));
    if(!reconnected&&!ready.length&&!missedError&&!missedCast&&!snapshot.more_updates)return;
    // Rebuild the original ordering first (including a multi-clip head).
    // A pending approval is also recoverable behind an already advanced ID.
    for(const [cursor,item] of updates){
      if(source!==this.source)return;
      if(item.revision===snapshot.revision||item.event==='catalog_changed')this.deliver(item,cursor,'snapshot',ready);
    }
    // A long reply may still have the cutscene header on a later page.
    // Never enqueue its approval ahead of those events.
    if(snapshot.more_updates){
      if(!reconnected&&source===this.source&&!document.hidden)this.repair('replay_gap');
      return;
    }
    for(const item of ready){
      if(source!==this.source)return;
      this.deliver(item,0,'snapshot');
    }
    if(!reconnected&&source===this.source&&!document.hidden&&(ready.length||missedError))
      this.repair(ready.length?'ready_gap':'error_gap');
  }
}
