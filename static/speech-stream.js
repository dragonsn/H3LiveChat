// One media clock for a whole answer. The server remuxes the published
// packets, retaining their original PTS, edit lists and AAC priming.
const MIME='video/mp4; codecs="avc1.4D4015,mp4a.40.2"';

export class SpeechStream {
  static supported(){
    const Source=window.ManagedMediaSource||window.MediaSource;
    return !!(Source?.isTypeSupported?.(MIME)&&window.ReadableStream&&
      new URLSearchParams(location.search).get('speechStream')!=='0');
  }
  constructor(fail,emit,fallback){
    const Source=window.ManagedMediaSource||window.MediaSource;
    this.source=new Source();
    this.fail=reason=>{if(!this.cancelled)fail(reason)};
    this.emit=emit;
    this.fallback=fallback;
    this.controller=new AbortController();
    this.requests=new Map();
    this.recent=new Map();
    this.offset=0;
    this.sampleReady=new Promise(resolve=>{this.releaseSample=resolve});
    this.ready=new Promise(resolve=>{
      this.start=()=>{this.started=true;resolve()};
    });
    this.chain=new Promise(resolve=>{
      this.source.addEventListener('sourceopen',resolve,{once:true});
      this.opened=resolve;
    });
  }
  attach(video){
    this.video=video;
    if(window.ManagedMediaSource){
      this.remote=video.disableRemotePlayback;
      video.disableRemotePlayback=true;
    }
    this.timer=setTimeout(()=>this.fail('sourceopen timeout'),3000);
    this.source.addEventListener('sourceopen',()=>clearTimeout(this.timer),{once:true});
    return URL.createObjectURL(this.source);
  }
  cancel(){
    if(this.cancelled)return;
    this.cancelled=true;
    if(this.remote!==undefined)this.video.disableRemotePlayback=this.remote;
    clearTimeout(this.timer);
    clearTimeout(this.preroll);
    clearTimeout(this.watchdog);
    this.start();
    this.releaseSample();
    this.controller.abort();
    this.opened();
    for(const ticket of this.requests.values())ticket.releaseSlot();
    this.requests.clear();
    this.recent.clear();
  }
  finish(){
    this.chain.then(()=>{
      if(!this.cancelled&&this.source.readyState==='open')this.source.endOfStream();
    }).catch(e=>this.fail(e.message));
  }
  watch(){
    clearTimeout(this.watchdog);
    this.watchdog=setTimeout(()=>this.fail('fragment download timeout'),12000);
  }
  // A request may be made during inference. Arm the header deadline
  // only once SSE approves this sequence and it reaches the decoder.
  async openPart(url,offset,etag,ticket){
    const local=new AbortController(),all=this.controller.signal;
    if(all.aborted)throw Error('cancelled');
    const stop=()=>local.abort();
    all.addEventListener('abort',stop,{once:true});
    const release=()=>all.removeEventListener('abort',stop);
    ticket.stop=stop;let opened=false;
    const headers=offset?{Range:'bytes='+offset+'-', 'If-Range':etag}:{};
    try{
      const start=performance.now();
      const r=await fetch(url,{signal:local.signal,headers,...(offset?{cache:'no-store'}:{})});
      if(!r.ok||!r.body){
        stop();
        return {error:'fragment HTTP '+r.status,retry:r.status>=500||r.status===408};
      }
      const size=Number(r.headers.get('Content-Length'));
      const tag=r.headers.get('ETag');
      if(offset){
        // A changed file or a proxy stripping Range must not splice
        // two representations or duplicate an already appended prefix.
        const expected='bytes '+offset+'-'+(ticket.total-1)+'/'+ticket.total;
        if(r.status!==206||tag!==etag||r.headers.get('Content-Range')!==expected||
           size!==ticket.total-offset){
          stop();return {error:'fragment range mismatch'};
        }
      }else if(r.status!==200){stop();return {error:'unexpected partial response'}}
      opened=true;
      return {body:r.body,headers:performance.now(),start,size,tag,release,
        timing:r.headers.get('Server-Timing')};
    }catch(e){return {error:e.message,retry:true}}
    finally{if(local.signal.aborted||!opened)release()}
  }
  async waitForNetwork(){
    if(this.cancelled||!this.buffer||globalThis.navigator?.onLine!==false)return;
    const signal=this.controller.signal;
    await new Promise(resolve=>{
      const finish=()=>{
        clearTimeout(timer);
        signal.removeEventListener('abort',finish);
        window.removeEventListener('online',finish);
        resolve();
      };
      const timer=setTimeout(finish,10000);
      signal.addEventListener('abort',finish,{once:true});
      window.addEventListener('online',finish,{once:true});
    });
    if(!this.cancelled)this.watch();
  }
  async approvedPart(ticket,promise){
    const deadline=setTimeout(()=>ticket.stop?.(),3500);
    try{return await promise}
    finally{clearTimeout(deadline)}
  }
  request(item){
    if(this.requests.has(item.sequence))return;
    if(item.role==='head'){
      this.compact=item.compact_count||0;
      if(item.adaptiveReserve&&item.continuous_audio&&!item.cutscene&&item.segment_count>8){
        this.generatedAt=item.at;
        this.headSequence=item.sequence;
      }
    }
    const url=new URL(item.url,location.href);
    url.searchParams.set('fragmented','1');
    if(item.role==='head')this.directed=!!item.cutscene;
    if(item.role==='head')this.pace=location.port==='8444'&&(item.segment_count>8||this.directed)&&
      new URLSearchParams(location.search).get('mediaPace')!=='0';
    if(this.pace)url.searchParams.set('pace','1');
    // Keep each managed-media fragment independently decodable. On the
    // affected phone the hole began at a non-keyframe and ended at the IDR.
    if(window.ManagedMediaSource)url.searchParams.set('keyframes','1');
    // Once the first sample shows a constrained link, don't let far-future
    // segments share bandwidth with the one currently due.
    // Keep at most two media responses in flight. N+1 may overlap N,
    // but N+2 cannot compete with N or fill every HTTP/1.1 socket.
    // A cutscene may request every clip before the first enqueue.
    // Reserve slots in request order, independent of the append chain.
    const prior=this.lastSlot, twoBack=this.previousSlot;
    const ticket={url};
    this.previousSlot=prior;
    this.lastSlot=new Promise(resolve=>{ticket.releaseSlot=resolve});
    ticket.response=(async()=>{
      if(item.role!=='head'){
        // A directed head can already be fully cached by the time
        // playback is released. Prefetch its successor while waiting,
        // then serialize rather than trusting the cached head estimate.
        if(!this.directed)await this.sampleReady;
        // Near the playback bitrate, overlap only after the previous
        // response has been consumed. No extra startup gate.
        if(this.slow||this.tight||(this.directed&&twoBack))await prior;
        else if(twoBack)await twoBack;
      }
      if(this.cancelled||this.sealed)return {error:'stream closed'};
      return this.openPart(url,0,null,ticket);
    })().catch(e=>({error:e.message}));
    this.requests.set(item.sequence,ticket);
  }
  // Only a long, continuous v2 answer opts in. Use server publication
  // intervals, never the time between body downloads or SSE deliveries.
  observe(item){
    if(this.started||this.cancelled||!Number.isFinite(this.generatedAt)||
       !Number.isFinite(item.at)||!(item.segment_count>8))return;
    const n=item.segment_index, remaining=item.segment_count-n;
    if(n===1){
      this.headAt=item.at;
      this.headClock=performance.now();
    }
    if(!this.headAt||remaining<0||!(item.duration>0))return;
    const elapsed=(item.at-this.headAt)*1000;
    // No measured gap yet. The first head includes native + Web writes
    // that overlap its successor. Retire this prior at the second ready.
    const cadence=n===1?(item.at-this.generatedAt)*1000-420:elapsed/(n-1);
    if(!(cadence>0))return;
    // Count already published time exactly. A normal continuation is
    // 119 frames. A compact window removes 17 frames from the runway.
    const normal=119/24;
    const shortSeen=Math.max(0,Math.round((n*normal-this.offset)*24/17));
    const shortLeft=Math.min(Math.max(0,remaining-1),Math.max(0,this.compact-shortSeen));
    const debt=elapsed+remaining*cadence-
      1000*(this.offset+(remaining-1)*normal-shortLeft*17/24);
    // Cover jitter and first decodable bytes. Always bound the deadline
    // relative to the FIRST enqueue, even when later estimates grow.
    this.approved=n;
    this.forecast=this.headClock+Math.min(14000,Math.max(0,debt)+1100);
    if(this.sampled)this.scheduleStart(item.sequence);
  }
  scheduleStart(sequence){
    if(this.started||this.cancelled)return;
    clearTimeout(this.preroll);
    const extra=Math.max(0,Math.max(this.networkStart,this.forecast||0)-performance.now());
    const plan=this.forecast>this.networkStart?{approved:this.approved}:{};
    this.emit('speech_reserve',{sequence:this.headSequence??sequence,...plan,transfer_ms:Math.round(this.transfer),
      extra_ms:Math.round(extra),...(this.full?{full:true}:{})});
    this.preroll=setTimeout(this.start,extra);
  }
  // SSE approves each item. Start downloading at 'generating', but append
  // only validated 'segment' events, in order, even if fetches finish early.
  enqueue(item){
    this.request(item);
    this.scheduled=item.sequence;
    item.streamOffset=this.offset;
    this.offset+=item.duration;
    this.observe(item);
    const ticket=this.requests.get(item.sequence);
    this.chain=this.chain.then(async()=>{
      if(this.cancelled||this.sealed)return;
      this.watch();
      let data=await this.approvedPart(ticket,ticket.response);
      if(!this.cancelled&&data.error&&data.retry){
        await this.waitForNetwork();
        if(this.cancelled)return;
        this.emit('speech_resume',{sequence:item.sequence,offset:0,reason:'headers'});
        data=await this.approvedPart(ticket,this.openPart(ticket.url,0,null,ticket));
      }
      if(this.cancelled)return;
      this.requests.delete(item.sequence);
      if(data.error){
        clearTimeout(this.watchdog);
        if(!this.buffer)throw Error(data.error);
        // No bytes of this clip entered the decoder. Play everything
        // already appended to its natural end, then resume with native MP4.
        this.sealed=item.sequence;
        this.source.endOfStream();
        this.fallback(item,data.error);
        return;
      }
      const sb=this.buffer??=this.source.addSourceBuffer(MIME);
      const played=this.video.currentTime;
      if(played>20){
        await this.update(()=>sb.remove(0,played-15));
        if(this.cancelled)return;
      }
      sb.timestampOffset=item.streamOffset;
      // Keep an AAC encoder's negative-time priming packet out of the
      // preceding sentence. Preserve all presentation frames at time zero.
      sb.appendWindowStart=Math.max(0,item.streamOffset-.0001);
      let reader=data.body.getReader(),part=data,retries=0;
      const resumable=data.size>0&&data.tag?.startsWith('"');
      ticket.total=data.size;
      const reading=performance.now();
      let bytes=0, chunks=[], normalStart=0;
      while(!this.cancelled){
        let result,failed=false;
        const timer=resumable?setTimeout(()=>ticket.stop(),2800):null;
        try{result=await reader.read()}
        catch(e){if(!resumable)throw e;failed=true}
        finally{clearTimeout(timer)}
        if(this.cancelled)return;
        if(failed||result.done){
          part.release();
          if(!data.size||bytes===data.size)break;
          if(!resumable||bytes>data.size||retries>=2)throw Error('short fragment');
          // The offset counts only bytes already consumed by SourceBuffer.
          // Keep its parser and clock alive across a short transport loss.
          do{
            this.watch();
            this.emit('speech_resume',{sequence:item.sequence,offset:bytes,total:data.size,attempt:++retries});
            await new Promise(resolve=>setTimeout(resolve,retries===1?120:750));
            if(this.cancelled)return;
            await this.waitForNetwork();
            if(this.cancelled)return;
            part=await this.approvedPart(ticket,this.openPart(ticket.url,bytes,data.tag,ticket));
            if(this.cancelled)return;
          }while(part.error&&part.retry&&retries<2);
          if(part.error)throw Error(part.error);
          if(part.tag!==data.tag||part.size!==data.size-bytes){ticket.stop();throw Error('fragment changed')}
          reader=part.body.getReader();
          continue;
        }
        const {value}=result;
        this.watch();
        bytes+=value.byteLength;
        if(bytes>1048576)chunks=null;
        else chunks?.push(value);
        await this.update(()=>sb.appendBuffer(value));
        if(sb.buffered.length&&sb.buffered.end(sb.buffered.length-1)>item.streamOffset+.08){
          this.playable=item.sequence;
        }
        if(!item.streamOffset&&!this.sampled&&(!data.size||bytes>=data.size*.12)){
          // A link slower than the encoded bitrate needs a reserve up
          // front. Estimate using body time only, excluding GPU + TTFB.
          this.sampled=true;
          const elapsed=performance.now()-reading;
          const transfer=data.size*elapsed/bytes;
          const deficit=transfer*1.06-item.duration*1000;
          this.slow=deficit>0;
          this.tight=transfer>.86*item.duration*1000;
          this.releaseSample();
          // A parent-conditioned head plays 119 frames instead of 124.
          // Budget for a 5.15 s next render plus its first fragment. A
          // complete 124-frame head already covers more of that work.
          // Two or more short windows can exhaust the reserve cumulatively
          // under CPU contention. Each leaves 17 fewer frames for the next
          // publication. Add bounded headroom only on these longer plans.
          const compactReserve=this.compact>1?Math.min(2200,550+this.compact*450):
            this.compact?550:250;
          // Allow one late render on extended answers as well. The final
          // transfer can otherwise land just after the previous clip ends.
          const reserve=Math.max(compactReserve,item.segment_count>8?1100:0,
            5150-item.duration*1000+Math.min(400,.10*transfer)+110);
          normalStart=reading+reserve;
          this.transfer=transfer;
          this.networkStart=this.slow?performance.now()+Math.min(20000,deficit*item.segment_count+800):
            normalStart;
          this.scheduleStart(item.sequence);
        }
      }
      if(this.cancelled)return;
      clearTimeout(this.watchdog);
      if(!bytes)throw Error('empty fragmented response');
      if(!item.streamOffset&&this.slow&&performance.now()-reading<item.duration*1000/1.06){
        // An early radio pause can make the first few packets look 5x
        // slower than the full response. Release a false long reserve.
        this.slow=false;
        this.full=true;
        this.transfer=performance.now()-reading;
        this.networkStart=normalStart;
        this.scheduleStart(item.sequence);
      }
      // Refine the initial estimate over complete segments. Do not sum
      // concurrent transfers, decoder queue time or the producer's wait.
      const ended=performance.now();
      const span=ended-Math.max(reading,this.lastComplete||0);
      this.lastComplete=ended;
      if(span>0&&!retries){
        const ratio=span/(1000*item.duration);
        this.loadRatio=this.loadRatio==null?ratio:.65*this.loadRatio+.35*ratio;
        if(this.loadRatio>.92)this.tight=true;
        else if(this.loadRatio<.74)this.tight=false;
      }
      // A stalled decoder can reopen these same MP4 packets in a native
      // element. Keep current and nearest successors, at most 4 MiB.
      // A later packet must never evict the clip that could be stalled.
      if(chunks&&this.recent.size<4){
        this.recent.set(item.sequence,new Blob(chunks,{type:'video/mp4'}));
      }
      // Every append for this sequence has completed, even if playback stalled.
      this.completed=item.sequence;
      if(!item.streamOffset&&!this.sampled){this.releaseSample();this.start()}
      this.emit('speech_download',{sequence:item.sequence,bytes,stream:true,retries,
        server_timing:data.timing,decoder_queue_ms:Math.round(reading-data.headers),
        headers_ms:Math.round(data.headers-data.start),body_ms:Math.round(performance.now()-data.headers)});
      if(item.final_segment){clearTimeout(this.preroll);this.start();this.source.endOfStream()}
    }).catch(e=>this.fail(e.message)).finally(ticket.releaseSlot);
  }
  repairTail(sequence){
    // Only replace the last complete append while it still owns the
    // timestampOffset. Never overwrite any part of a later sentence.
    const blob=this.recent.get(sequence);
    if(!blob||this.repaired===sequence||this.scheduled!==sequence||this.completed!==sequence||
       this.buffer.updating||this.sealed||this.source.readyState!=='open')return false;
    this.repaired=sequence;
    this.chain=this.chain.then(async()=>{
      const bytes=await blob.arrayBuffer();
      if(!this.cancelled)await this.update(()=>this.buffer.appendBuffer(bytes));
    }).catch(()=>{this.repairFailed=sequence});
    return true;
  }
  update(operation){
    return new Promise((resolve,reject)=>{
      const sb=this.buffer, signal=this.controller.signal;
      const finish=()=>{
        sb.removeEventListener('updateend',finish);
        sb.removeEventListener('error',error);
        signal.removeEventListener('abort',finish);
        resolve();
      };
      const error=()=>{reject(Error('fragment decode'));finish()};
      sb.addEventListener('updateend',finish);
      sb.addEventListener('error',error);
      signal.addEventListener('abort',finish);
      try{operation()}catch(e){reject(e);finish()}
    });
  }
}
