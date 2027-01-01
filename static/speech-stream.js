// One media clock for a whole answer. The server remuxes the published
// packets, retaining their original PTS, edit lists and AAC priming.
const MIME='video/mp4; codecs="avc1.4D4015,mp4a.40.2"';
const VIDEO='video/mp4; codecs="avc1.4D4015"';

export class SpeechStream {
  static liveSupported(silent){
    const Source=globalThis.ManagedMediaSource||globalThis.MediaSource;
    return !!(Source?.isTypeSupported?.(silent?VIDEO:MIME)&&globalThis.ReadableStream&&
      new URLSearchParams(location.search).get('liveFragments')!=='0');
  }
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
    this.releaseLive?.();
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
  async openPart(url,offset,etag,ticket,fresh=false){
    const local=new AbortController(),all=this.controller.signal;
    if(all.aborted)throw Error('cancelled');
    const stop=()=>local.abort();
    all.addEventListener('abort',stop,{once:true});
    const release=()=>all.removeEventListener('abort',stop);
    ticket.stop=stop;let opened=false;
    const headers=offset?{Range:'bytes='+offset+'-', 'If-Range':etag}:{};
    try{
      const start=performance.now();
      ticket.sent=start;
      // A retry must not queue behind the stalled cache fill, even when
      // the original response never delivered its headers.
      const r=await fetch(url,{signal:local.signal,headers,...(this.live?{priority:'high'}:{}),
        ...(fresh||etag?{cache:'no-store'}:{})});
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
  // Only spend a playing continuation's runway. Never time inference,
  // a paused player, first play or the last recovery attempt this way.
  deadline(item,attempt,limit,phase=''){
    const v=this.video;
    if(this.live&&phase==='read'&&attempt===0){
      // Range recovery still needs a round trip and a decodable fragment.
      // Only shorten the first idle-read deadline after receiving bytes.
      // A reconnect or a busy decoder must not trigger a retry storm.
      if(!this.liveBytes||globalThis.document?.hidden)return Math.min(limit,1350);
      const available=this.runway()*1000;
      return Math.min(limit,1350,Math.max(350,(available-800)*.5));
    }
    if(!this.started||!v||v.paused||!(item.streamOffset>0)||attempt>=2)return limit;
    let edge=item.streamOffset;
    // A partial fragment may already have playable samples, even when
    // the clock has crossed this sentence's boundary. Ignore future holes.
    const ranges=v.buffered;
    for(let i=0;i<ranges?.length;i++){
      if(ranges.start(i)<=v.currentTime+.02&&ranges.end(i)>=v.currentTime){
        edge=Math.max(edge,ranges.end(i));
        break;
      }
    }
    const ahead=(edge-v.currentTime)*1000;
    const sample=this.readSample;
    if(phase&&sample&&!this.tight&&!this.slow&&sample.fragment>50&&sample.gap<125){
      // The first decodable fragment still has to cross the link after
      // each empty read. Leave a quarter second for each new request.
      // Count an early partial recovery while the prior clip plays.
      // The replacement request has to make a full round trip. Keep
      // its half-second minimum, even on a low-jitter link.
      const floor=phase==='retry'?500:Math.max(200,4*sample.gap);
      const allowance=250*(3-attempt)+Math.min(800,sample.fragment);
      return Math.min(limit,Math.max(floor,(ahead-allowance)/(3-attempt)));
    }
    return Math.min(limit,Math.max(500,(ahead-250)/(3-attempt)));
  }
  async approvedPart(ticket,promise,timeout=3500){
    let expired=false;
    const deadline=setTimeout(()=>{expired=true;ticket.stop?.()},timeout);
    try{
      const data=await promise;
      if(data.error&&expired)data.expired=true;
      return data;
    }
    finally{clearTimeout(deadline)}
  }
  request(item){
    if(this.requests.has(item.sequence))return;
    if(item.role==='head'){
      this.compact=item.compact_count||0;
      if(item.continuous_audio&&!item.cutscene&&Number.isInteger(item.segment_count)&&
         item.segment_count>8&&item.segment_count<=80)this.longCount=item.segment_count;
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
    if(this.live){
      url.searchParams.set('live','1');
      if(location.port==='8444')url.searchParams.set('pace','1');
    }
    // Keep each managed-media fragment independently decodable. On the
    // affected phone the hole began at a non-keyframe and ended at the IDR.
    if(window.ManagedMediaSource)url.searchParams.set('keyframes','1');
    // Once the first sample shows a constrained link, don't let far-future
    // segments share bandwidth with the one currently due.
    // Keep at most two media responses in flight. N+1 may overlap N,
    // but N+2 cannot compete with N or fill every HTTP/1.1 socket.
    // A cutscene may request every clip before the first enqueue.
    // Reserve slots in request order, independent of the append chain.
    const prior=this.lastSlot, twoBack=this.previousSlot, tail=this.lastTail;
    const ticket={url};
    this.previousSlot=prior;
    this.lastSlot=new Promise(resolve=>{ticket.releaseSlot=resolve});
    this.lastTail=new Promise(resolve=>{ticket.releaseTail=resolve});
    ticket.response=(async()=>{
      if(item.role!=='head'){
        // A directed head can already be fully cached by the time
        // playback is released. Prefetch its successor while waiting,
        // then serialize rather than trusting the cached head estimate.
        if(!this.directed)await this.sampleReady;
        if(this.slow&&!this.directed&&prior){
          if(twoBack)await twoBack;
          await Promise.race([prior,tail]);
        }else if(this.slow||this.tight||(this.directed&&twoBack))await prior;
        else if(twoBack)await twoBack;
      }
      if(this.cancelled||this.sealed)return {error:'stream closed'};
      return this.openPart(url,0,null,ticket);
    })().catch(e=>({error:e.message}));
    this.requests.set(item.sequence,ticket);
  }
  // Short answers can exhaust their reserve on generation alone.
  // Use only this head's measured work. Wall time excludes planning and
  // queueing. Writing the native file can overlap the next generation.
  producerReserve(item,transfer){
    const p=item.perf, remaining=item.segment_count-1;
    if(item.role!=='head'||!Number.isInteger(remaining)||remaining<1||remaining>7||
       ![119,124].includes(item.frames)||Math.abs(item.duration*24-item.frames)>.01||
       ![p?.wall_ms,p?.dit_ms,p?.decode_ms,p?.io_ms,p?.publish_transcode_ms].every(
         v=>Number.isFinite(v)&&v>=0))return 0;
    // A fresh 124-frame head is followed by 141-frame conditioned work
    // (119 visible frames). A directed head may publish just 119 of 124.
    const prefixCost=item.frames===124||this.directed?(p.dit_ms+p.decode_ms)*17/124:0;
    const overlap=Number.isFinite(p.native_writer_wait_ms)&&p.native_writer_wait_ms>=0;
    const cadence=p.wall_ms-(overlap?p.native_writer_wait_ms:0)+prefixCost;
    // With a late tail allow for one serialized publication. A directed
    // sequence can also cross a non-prefetchable action boundary.
    let publication=overlap?0:p.publish_transcode_ms;
    if(this.directed&&remaining>1)publication+=p.io_ms+p.publish_transcode_ms;
    const debt=remaining*cadence+publication-(item.duration+(remaining-1)*119/24)*1000;
    // MMS needs a whole keyframe group. The ordinary 250 ms fragments
    // can start earlier on the same link.
    const decodeLead=Math.min(600,transfer*(window.ManagedMediaSource ? .18 : .08));
    return debt>0?Math.min(6500,debt+250+decodeLead+(this.directed?100:0)):0;
  }
  // In long answers, a small generation deficit can accumulate long after
  // network sampling has finished. Estimate it only for measured, overlapping
  // H3 windows. Multiple approvals can refine the estimate before first play.
  observeProducer(item){
    const n=item.segment_index, p=item.perf;
    if(this.started||this.cancelled||!this.longCount||item.segment_count!==this.longCount||
       !Number.isInteger(n)||n<1||n>this.longCount||!Number.isFinite(item.at)||
       ![102,119,124].includes(item.frames)||!(Math.abs(item.duration*24-item.frames)<.01))return;
    if(![p?.wall_ms,p?.dit_ms,p?.encode_ms,p?.tela_http_total_ms,p?.native_writer_wait_ms].every(
         x=>Number.isFinite(x)&&x>=0)||p.dit_ms<=0||p.dit_ms>p.wall_ms||
       p.native_writer_wait_ms>p.wall_ms)return;
    const send=Math.max(0,Math.min(125,p.tela_http_total_ms-p.wall_ms));
    const cost=p.wall_ms-p.native_writer_wait_ms+send;
    if(n===1){
      if(item.role!=='head'||item.frames===102||this.production||
         !Number.isInteger(this.compact)||this.compact<0||this.compact>this.longCount-2)return;
      // The extra 17 latent frames affect the denoiser. The CPU MP4 writer
      // overlaps the next request. Exclude a slow queue from the projection.
      const step=p.dit_ms*17/(item.frames===124?124:141);
      const cadence=cost+(item.frames===124?step:0);
      this.production={clock:performance.now(),at:item.at,last:item.at,sequence:item.sequence,
        seen:0,short:0,step,cadence,encode:0,work:0};
    }
    const plan=this.production;
    if(!plan||n!==plan.seen+1||item.sequence!==plan.sequence+n-1||
       (n>1&&(item.at<=plan.last||item.frames===124)))return;
    plan.seen=n;
    plan.last=item.at;
    if(item.frames===102)plan.short++;
    if(n>1){
      plan.encode+=p.encode_ms;
      plan.work+=cost;
    }
    const remaining=this.longCount-n;
    const elapsed=(item.at-plan.at)*1000;
    const local=Math.min(elapsed,Math.max(0,performance.now()-plan.clock));
    // The first publication can take longer than the next one and overlap
    // its inference. That makes the first arrival gap an optimistic sample.
    const measured=n===1?plan.cadence:(Math.max(elapsed,plan.work)+plan.short*plan.step)/(n-1);
    // A common opening can hit the text cache before unique lines miss.
    // Allow roughly a tenth of one denoising pass for an uncached prompt.
    const encode=n===1?p.encode_ms:plan.encode/(n-1);
    const promptBudget=Math.min(500,(plan.step*141/17)*.10);
    const cadence=measured+Math.max(0,promptBudget-encode);
    const compact=Math.min(Math.max(0,remaining-1),Math.max(0,this.compact-plan.short));
    const shortfall=compact*Math.max(0,17000/24-plan.step);
    const debt=local+remaining*cadence+shortfall-(this.offset+(remaining-1)*119/24)*1000;
    plan.debt=remaining&&debt>0?debt:0;
    // A compact clip can arrive early even as full windows fall behind.
    // Cached openings also understate how much unique prompts cost later.
    // On conflicting samples reserve the observed encode shortfall for
    // half the remaining windows, bounded by half a normal clip. Rebuild
    // from a full sample only, never accumulate across compact approvals.
    plan.nextCompact=0;
    if(item.frames===119){
      plan.fullDebt=plan.debt;
      plan.encodeGap=Math.max(0,promptBudget-encode);
      // A warm full window can put start within a few milliseconds of
      // a compact approval. Project its arrival on the local head clock.
      if(n>1&&compact&&plan.debt&&plan.encodeGap)
        plan.nextCompact=local+measured-plan.step;
    }
    if(item.frames===102&&plan.debt&&plan.fullDebt>plan.debt)
      plan.debt=plan.fullDebt+Math.min(plan.step,17000/24)+
        Math.min(119000/48,plan.encodeGap*remaining/2);
    if(this.sampled)this.scheduleStart(plan.sequence);
  }
  refineTransfer(item,span,ended){
    // The first 12% can badly misprice a sustained slow connection. Only
    // adjust before play. Charge active transfer time once, never SSE
    // gaps, waiting for the producer, retries or another stream's queue.
    const pending=this.networkPlan;
    if(!pending||this.started||this.cancelled||!this.slow||!(span>0)||
       item.segment_index!==pending.samples+1||item.segment_count!==pending.count)return;
    if(!(item.duration>0&&Number.isFinite(item.duration)))return;
    pending.active+=span;
    pending.media+=item.duration*1000;
    pending.samples++;
    const average=pending.active/pending.samples, left=pending.count-pending.samples;
    if(!left)return;
    // A compact window has fewer bytes and fewer playable seconds.
    // Extrapolate by media time, so its small file cannot release a
    // long reserve just before several full windows. Keep some room for
    // bitrate variation as the estimate converges.
    if(span>item.duration*1000)pending.slow++;
    const limit=pending.slow>=2?Math.min(40000,pending.duration):20000;
    const margin=.10/Math.sqrt(Math.max(1,pending.samples-1));
    const future=Math.max(0,pending.duration-pending.media)*pending.active/pending.media;
    // A complete 1 s GOP can still be in transit near the end of a
    // managed-media answer. Bound this allowance to one such transfer.
    const tail=window.ManagedMediaSource?Math.min(2000,average*.20):750;
    const estimate=ended+future*(1+margin)-pending.duration+tail;
    const target=Math.min(pending.origin+limit,Math.max(pending.floor,estimate));
    if(Math.abs(target-this.networkStart)<100)return;
    this.networkStart=target;
    this.transfer=average;
    this.full=true;
    this.scheduleStart(pending.head);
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
    const producer=this.production;
    // One anomalous head may buy at most 9 s. Require observed late
    // arrivals to extend the deadline. Never accumulate relative delays.
    let lead=0;
    if(producer?.debt){
      lead=producer.debt+650+Math.min(1600,(this.transfer||0)*(window.ManagedMediaSource ? .22 : .10));
      // If a compact sample is due around first play, let it inform the
      // forecast. Wait at most one measured step, even if it never comes.
      if(producer.nextCompact){
        const margin=Math.min(producer.step,17000/24);
        const gap=producer.nextCompact-lead;
        if(Math.abs(gap)<margin)lead+=margin+Math.min(0,gap);
      }
      lead=Math.min(40000,9000*producer.seen,lead);
    }
    const deadline=lead?producer.clock+lead:0;
    const extra=Math.max(0,Math.max(this.networkStart,this.forecast||0,this.producerStart||0,deadline)-performance.now());
    const plan=this.forecast>this.networkStart?{approved:this.approved}:{};
    if(this.producerStart>this.networkStart)plan.producer_ms=Math.round(this.producerMs);
    if(deadline>this.networkStart)Object.assign(plan,{producer_ms:Math.round(lead),approved:producer.seen});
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
    this.observeProducer(item);
    this.observe(item);
    const ticket=this.requests.get(item.sequence);
    const approved=performance.now();
    this.chain=this.chain.then(async()=>{
      if(this.cancelled||this.sealed)return;
      this.watch();
      // Only a prefetch which already had time to reach the server can
      // use the missing-fragment budget for its first header deadline.
      const pending=Number.isFinite(ticket.sent)&&approved-ticket.sent>=500;
      let timeout=this.deadline(item,0,3500,pending?'prefetch':''),headerRetries=0;
      let data=await this.approvedPart(ticket,ticket.response,timeout);
      const shortFirst=data.expired&&timeout<3500;
      while(!this.cancelled&&data.error&&data.retry){
        // Keep one normal retry. Only a pair of abbreviated deadlines
        // warrants a third GET. HTTP errors still take the original path.
        if(headerRetries>=2||(headerRetries&&(!shortFirst||!data.expired||timeout>=3500)))break;
        await this.waitForNetwork();
        if(this.cancelled)return;
        this.emit('speech_resume',{sequence:item.sequence,offset:0,reason:'headers',
          attempt:++headerRetries,deadline_ms:Math.round(timeout),expired:!!data.expired});
        this.watch();
        timeout=this.deadline(item,headerRetries,3500,'retry');
        data=await this.approvedPart(ticket,this.openPart(ticket.url,0,null,ticket,true),timeout);
      }
      if(this.cancelled)return;
      this.requests.delete(item.sequence);
      if(data.error){
        clearTimeout(this.watchdog);
        if(!this.buffer)throw Error(data.error);
        // No bytes of this clip entered the decoder. Play everything
        // already appended to its natural end, then resume with native MP4.
        this.sealed=item.sequence;
        // Later fragments can already be in flight after a snapshot replay.
        // They cannot be appended and must not compete with the native GET.
        this.controller.abort();
        this.source.endOfStream();
        this.fallback(item,data.error);
        return;
      }
      const sb=this.buffer??=this.source.addSourceBuffer(this.silent?VIDEO:MIME);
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
      let bytes=0, chunks=[], normalStart=0, firstByte, playableAt, maxRead=0, recoveryMs=0;
      while(!this.cancelled){
        let result,failed=false,expired=false;
        // Reset on every chunk. A moving download has no total time limit.
        // A short first Range can already play on direct MSE, even
        // though most of the clip is still missing. If that request
        // also stalls, protect the tail before the next GET overlaps.
        const earlyResume=retries===1&&bytes<=data.size*.20&&this.video.currentTime<item.streamOffset;
        const phase=this.live||playableAt===undefined||earlyResume?'read':'';
        const timeout=this.deadline(item,retries,2800,phase),readAt=performance.now();
        const timer=resumable?setTimeout(()=>{expired=true;ticket.stop()},timeout):null;
        try{result=await reader.read()}
        catch(e){if(!resumable)throw e;failed=true}
        finally{clearTimeout(timer)}
        if(this.cancelled)return;
        maxRead=Math.max(maxRead,performance.now()-readAt);
        if(failed||result.done){
          part.release();
          if(!data.size||bytes===data.size)break;
          if(!resumable||bytes>data.size||retries>=2)throw Error('short fragment');
          // The offset counts only bytes already consumed by SourceBuffer.
          // Keep its parser and clock alive across a short transport loss.
          let retryDeadline=timeout;
          do{
            this.watch();
            this.emit('speech_resume',{sequence:item.sequence,offset:bytes,total:data.size,attempt:++retries,
              reason:part.error?'range_headers':'body',expired,deadline_ms:Math.round(retryDeadline)});
            // The deadline itself has already spaced these attempts.
            if(!expired||retryDeadline>=(part.error?3500:2800)){
              await new Promise(resolve=>setTimeout(resolve,retries===1?120:750));
            }
            if(this.cancelled)return;
            await this.waitForNetwork();
            if(this.cancelled)return;
            retryDeadline=this.deadline(item,retries,3500);
            part=await this.approvedPart(ticket,this.openPart(ticket.url,bytes,data.tag,ticket),retryDeadline);
            expired=!!part.expired;
            if(this.cancelled)return;
          }while(part.error&&part.retry&&retries<2);
          if(part.error)throw Error(part.error);
          if(part.tag!==data.tag||part.size!==data.size-bytes){ticket.stop();throw Error('fragment changed')}
          reader=part.body.getReader();
          // A dead connection contributes no throughput sample. Preserve
          // its wall time in the diagnostics, not in the startup forecast.
          recoveryMs+=performance.now()-readAt;
          continue;
        }
        const {value}=result;
        this.watch();
        if(value.byteLength)firstByte??=performance.now();
        bytes+=value.byteLength;
        // On a saturated link, hide the next request's round trip under
        // the last few packets. Keep the actual slot until append finishes.
        if(this.slow&&data.size&&data.size-bytes<=Math.min(8192,data.size*.04))ticket.releaseTail();
        if(bytes>1048576)chunks=null;
        else chunks?.push(value);
        await this.update(()=>sb.appendBuffer(value));
        if(sb.buffered.length&&sb.buffered.end(sb.buffered.length-1)>item.streamOffset+.08){
          playableAt??=performance.now();
          this.playable=item.sequence;
        }
        if(this.live){
          this.liveBytes=bytes;
          // One approved window per decoder. Do not apply the long-answer
          // reserve or wait for the final byte before releasing playback.
          const known=this.linkRate?.();
          const bodySeconds=known&&data.size?8*data.size/known/1000:0;
          const runway=Math.min(1,.40+Math.max(0,bodySeconds-.9*item.duration));
          if(!this.started&&sb.buffered.length&&sb.buffered.end(0)>=runway)this.start();
          const sampleMs=performance.now()-firstByte;
          if(this.sampleRate&&sampleMs>=700&&bytes>=32768){
            this.sampleRate(Math.max(1,Math.round(8*bytes/sampleMs)));
            this.sampleRate=null;
          }
          continue;
        }
        if(!item.streamOffset&&!this.sampled&&(!data.size||bytes>=data.size*.12)){
          // A link slower than the encoded bitrate needs a reserve up
          // front. Estimate using body time only, excluding GPU + TTFB.
          this.sampled=true;
          const elapsed=Math.max(0,performance.now()-reading-recoveryMs);
          const transfer=data.size*elapsed/bytes;
          const deficit=transfer*1.06-item.duration*1000;
          this.slow=deficit>0;
          this.tight=transfer>.86*item.duration*1000;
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
          // A keyframe-aligned partial read may need a complete second
          // of video before decoding. Cover two such transfers on managed
          // links and one on direct, within the existing long-reply floor.
          const recovery=!this.directed&&item.segment_count>1?
            Math.min(1100,transfer*(window.ManagedMediaSource ? .40 : .20)):0;
          const reserve=Math.max(compactReserve,recovery,item.segment_count>8?1100:0,
            5150-item.duration*1000+Math.min(400,.10*transfer)+110);
          // A replay can approve the successor before we sample the head.
          // If two downloads sharing the link would outlast the head's
          // playout budget, finish its response before fetching the next.
          if(!this.directed&&this.scheduled>item.sequence&&
             2*transfer>reserve+item.duration*1000)this.tight=true;
          this.releaseSample();
          normalStart=reading+reserve;
          // Start the budget at approval, not the end of a slow sample.
          // A snapshot may already contain subsequent approved clips.
          if(this.scheduled===item.sequence){
            this.producerMs=this.producerReserve(item,transfer);
            if(this.producerMs)this.producerStart=approved+this.producerMs;
          }
          this.transfer=transfer;
          this.networkStart=this.slow?performance.now()+Math.min(20000,deficit*item.segment_count+800):
            normalStart;
          if(this.slow&&item.segment_count>2&&!this.directed){
            const duration=item.duration+(item.segment_count-1)*119/24-this.compact*17/24;
            this.networkPlan={head:item.sequence,origin:reading,floor:normalStart,duration:duration*1000,
              count:item.segment_count,active:0,media:0,samples:0,slow:0};
          }
          this.scheduleStart(item.sequence);
        }
      }
      if(this.cancelled)return;
      clearTimeout(this.watchdog);
      if(!bytes)throw Error('empty fragmented response');
      const transferMs=performance.now()-reading-recoveryMs;
      if(!item.streamOffset&&this.slow&&transferMs<item.duration*1000/1.06){
        // An early radio pause can make the first few packets look 5x
        // slower than the full response. Release a false long reserve.
        this.slow=false;
        this.full=true;
        this.transfer=transferMs;
        this.networkStart=normalStart;
        this.scheduleStart(item.sequence);
      }
      // Refine the initial estimate over complete segments. Do not sum
      // concurrent transfers, decoder queue time or the producer's wait.
      const ended=performance.now();
      const span=ended-Math.max(reading,this.lastComplete||0);
      this.lastComplete=ended;
      this.readSample=null;
      if(!this.live&&span>0&&!retries&&!headerRetries){
        if(playableAt>reading)
          this.readSample={fragment:playableAt-reading,gap:maxRead};
        this.refineTransfer(item,span,ended);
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
        header_retries:headerRetries,recovery_ms:Math.round(recoveryMs),approval_to_first_ms:Math.round(firstByte-approved),
        approval_to_buffer_ms:playableAt===undefined?null:Math.round(playableAt-approved),
        first_byte_ms:Math.round(firstByte-reading),max_read_ms:Math.round(maxRead),
        server_timing:data.timing,decoder_queue_ms:Math.round(reading-data.headers),
        headers_ms:Math.round(data.headers-data.start),body_ms:Math.round(performance.now()-data.headers)});
      if(item.final_segment){clearTimeout(this.preroll);this.start();this.source.endOfStream()}
    }).catch(e=>this.fail(e.message)).finally(()=>{
      ticket.releaseSlot();
      this.releaseLive?.();
    });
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
