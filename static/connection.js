// One recovery owner for HTTP, SSE and voice. No transport has its own retry loop.
export class ConnectionState {
  constructor({recover,changed,mark}) {
    this.recover=recover;this.changed=changed;this.mark=mark;
    this.state={status:'connecting',service:'unknown',events:'closed',voice:'off',microphone:'off',attempt:0};
    this.generation=0;this.timer=null;this.running=null;this.stopped=false;this.noticePending=false;
  }
  update(change){Object.assign(this.state,change);this.changed({...this.state})}
  failure(channel){
    if(this.stopped)return;
    this.noticePending=true;
    this.update({status:'recovering',...(channel==='voice'?{voice:'connecting'}:{service:'down',events:'closed'})});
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
    const generation=this.generation;
    this.running=(async()=>{
      try {
        await this.recover();
        if(this.stopped||generation!==this.generation)return false;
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
