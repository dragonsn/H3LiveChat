// Progress transport never queues more than one replaceable observation.
export class PlaybackClockSender {
  constructor(session,send=(...args)=>globalThis.fetch(...args)){this.session=session;this.send=send;this.latest=null;this.busy=false}
  push(report){
    const page=this.session();
    if(!page.sid||!page.attachment||page.revision!==report.revision)return;
    this.latest={...page,...report};this.pump();
  }
  async pump(){
    if(this.busy||!this.latest)return;
    const item=this.latest,page=this.session();this.latest=null;
    if(item.sid!==page.sid||item.attachment!==page.attachment||item.revision!==page.revision)return;
    this.busy=true;
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),2000);
    try{await this.send(`/api/sessions/${item.sid}/playhead`,{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(item),signal:controller.signal})}
    catch{} // No progress credit is granted when transport fails.
    finally{clearTimeout(timer);this.busy=false;if(this.latest)this.pump()}
  }
}
