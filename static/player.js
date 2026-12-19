import {SpeechStream} from './speech-stream.js?v=20261218-net2';
// Keep the last presented image on the scene canvas until a successor decodes.
export class CharacterPlayer {
  constructor(canvas,onEvent){
    this.canvas=canvas;this.ctx=canvas.getContext('2d',{alpha:false});this.emit=onEvent;
    this.scene=document.createElement('canvas');this.scene.width=canvas.width;this.scene.height=canvas.height;
    this.sc=this.scene.getContext('2d',{alpha:false});
    this.outgoing=document.createElement('canvas');
    this.outgoing.width=this.scene.width;this.outgoing.height=this.scene.height;
    this.outCtx=this.outgoing.getContext('2d',{alpha:false});
    this.smooth=new URLSearchParams(location.search).get('smooth')==='1';
    this.sample=document.createElement('canvas');this.sample.width=96;this.sample.height=64;
    this.sctx=this.sample.getContext('2d',{willReadFrequently:true});
    this.pool=new Map();this.assets={};this.characters=[];
    this.speechDownloads=new Map();
    this.directAudio=/iPad|iPhone|iPod/.test(navigator.userAgent)||(navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)||(/Safari/.test(navigator.userAgent)&&!/Chrome|Chromium|Edg/.test(navigator.userAgent));
    this.buffering=null;this.failedItem=null;this.videoSerial=0;
    this.character=null;this.current=null;this.queue=[];this.listen=false;this.thinking=false;
    this.revision=0;this.drained=false;this.startedReply=false;this.hasFrame=false;
    this.switching=false;this.playGeneration=0;this.audio=null;this.recordDest=null;this.unlocked=false;
    this.interacted=false;this.autoplayVideo=null;
    if(typeof window!=='undefined'&&window.addEventListener){
      const interact=()=>{this.interacted=true;this.resumeOutput()};
      for(const t of ['pointerdown','touchend','keydown','click'])window.addEventListener(t,interact,{passive:true});
    }
    this.caption='说一句话，开启今天的对话。';this.state='idle';this.lastSample=0;
    this.previousPixels=null;this.stillAt=performance.now();this.maxStatic=0;this.boundaryLog=[];
    this.motionSamples=[];this.lastHeartbeat=0;this.lastNow=performance.now();this.lastDecode=0;
    this.boundaryPending=null;this.recording=null;this.fallbackSeconds=0;
    this.animation=requestAnimationFrame(t=>this.tick(t));
  }
  async setup(characters,assets){
    this.characters=characters;this.assets=assets;
  }
  get beforeInteraction(){
    return !this.interacted&&!this.unlocked&&!navigator.userActivation?.hasBeenActive;
  }
  resumeOutput(activate=false){
    if(this.stopped)return;
    if(this.audio&&(activate||this.audio.state!=='running'))this.audio.resume().catch(()=>{});
    this.loadingEntry?.retryPlay?.();
  }
  unlock(){
    // Run the activation-sensitive calls before yielding to permission or network requests.
    this.unlocked=true;
    if(this.directAudio){
      if(!this.directVideo)this.directVideo=this.makeVideo();
      if(!this.directVideo.hasAttribute('src')){
        this.directVideo.h3Entry=null;
        this.directVideo.src='/static/media-unlock.mp4';
        this.directVideo.loop=true;
      }
      if(!this.directVideo.h3Entry)this.directVideo.play()?.catch(()=>{});
      this.resumeOutput();
      return;
    }
    if(!this.audio){
      const OutputAudioContext=window.AudioContext||window.webkitAudioContext;
      if(!OutputAudioContext){this.directAudio=true;return this.unlock()}
      this.audio=new OutputAudioContext();
      this.recordDest=this.audio.createMediaStreamDestination();
    }
    this.resumeOutput(true);
  }
  connect(entry){
    if(this.directAudio||entry.node||!this.audio)return;
    entry.node=this.audio.createMediaElementSource(entry.video);
    entry.node.connect(this.audio.destination);
    entry.node.connect(this.recordDest);
    // Measure only this clip, in parallel with playback and recording.
    entry.analyser=this.audio.createAnalyser();entry.analyser.fftSize=256;
    entry.node.connect(entry.analyser);entry.audioSamples=new Float32Array(256);
  }
  makeVideo(){
    const video=document.createElement('video');video.preload='auto';video.playsInline=true;
    video.setAttribute('playsinline','');video.setAttribute('webkit-playsinline','');
    video.dataset.mediaId=String(++this.videoSerial);
    video.style.cssText='position:fixed;width:2px;height:2px;opacity:0.01;pointer-events:none;bottom:0;left:0';document.body.append(video);
    for(const ev of ['loadedmetadata','loadeddata','canplay','playing','timeupdate','waiting','stalled','suspend','abort','ended','error']){
      video.addEventListener(ev,()=>{const e=video.h3Entry;if(!e)return;
        if(ev==='error'){
          e.mediaError=true;
          if(e.stream){e.stream.fail('media error');return}
        }
        if(ev==='waiting'&&e.stream&&!e.stall)e.stall={time:video.currentTime};
        // After a fallback the final native clip can dispatch ended
        // before its ended getter agrees. Advance only at its actual
        // endpoint, never on a stalled MSE clock or a reused element.
        if(ev==='ended'&&this.current?.entry===e&&(video.ended||
           (!e.stream&&e.item.final_segment&&video.duration>0&&
            Math.abs(video.duration-video.currentTime)<.02)))this.current.ended=true;
        this.emit('media',{name:ev,element_id:video.dataset.mediaId,sequence:e.item.sequence,revision:e.item.revision,
          url:String(e.item.url).split('/').slice(-2).join('/'),rs:video.readyState,network_state:video.networkState,
          paused:video.paused,muted:video.muted,t:+video.currentTime.toFixed(3),error_code:video.error?.code||null,
          route:e.node?'webaudio':'direct',audio_decoded_bytes:video.webkitAudioDecodedByteCount??null});
      });
    }
    if(video.requestVideoFrameCallback){const onFrame=()=>{if(video.h3Entry)video.h3Entry.decodedAt=performance.now();video.requestVideoFrameCallback(onFrame)};video.requestVideoFrameCallback(onFrame)}
    return video;
  }
  // Safari grants audio to one element. Download *bytes* without touching
  // that element or its clock until the previous clip has actually ended.
  prepareSegment(item){
    if(this.stopped||this.disconnected||item.revision!==this.revision)return;
    if(item.sequence<=this.lastSequence||this.queue.some(q=>q.sequence===item.sequence))return;
    if(item.role==='head'&&item.continuous_audio&&!this.speechStream&&!this.streamStalled&&SpeechStream.supported()){
      try{this.speechStream=new SpeechStream(reason=>this.recoverStream(reason),this.emit,(next,reason)=>{
        this.emit('stream_fallback',{sequence:next.sequence,reason});
        if(this.directAudio)this.downloadSpeech(next);
        else this.preload(next).catch(()=>{});
      })}
      catch(error){this.emit('stream_fallback',{reason:error.message})}
    }
    if(item.role==='head')this.emit('speech_route',{sequence:item.sequence,revision:item.revision,
      route:this.speechStream?(window.ManagedMediaSource?'keyframes':'stream'):'native',
      managed:!!window.ManagedMediaSource,previousStall:!!(this.streamStalled||this.managedRetried)});
    if(this.speechStream&&!this.speechStream.sealed){this.speechStream.request(item);return}
    if(item.whole){this.downloadSpeech(item);return}
    if(!this.directAudio)return this.preload(item);
    if(item.role==='head'&&!(item.segment_count>1)){
      if(this.state!=='speech'&&!this.current?.item.audible&&!this.buffering)return this.preload(item);
      return;
    }
    this.downloadSpeech(item);
  }
  // Prebuffer validated media without giving it the playback clock. MSE
  // appends serially. Native playback uses the same bounded blob downloads.
  async stageSegment(item,stream){
    if(this.stopped||this.disconnected||item.revision!==this.revision)throw Error('stale reply');
    if(stream){
      if(this.speechStream!==stream||stream.sealed)throw Error('stream unavailable');
      stream.enqueue(item);
      const appended=stream.chain;
      if(item.role==='head')await this.preload(item);
      await appended;
      if(stream.cancelled||stream.sealed||!(stream.completed>=item.sequence))throw Error('append incomplete');
    }else{
      const ticket=this.speechDownloads.get(item.url);
      const blob=await ticket?.ready;
      if(!blob||ticket.controller.signal.aborted)throw Error('download incomplete');
      // Warm separate desktop decoders for a short reply only. Safari
      // owns a single gesture-authorized element, never replace it early.
      if(!this.directAudio&&item.segment_count<=4){
        const entry=await this.preload(item,blob);
        if(entry.mediaError)throw Error('decode failed');
      }
    }
    item.staged=true;
  }
  downloadSpeech(item){
    if(this.speechDownloads.has(item.url)||this.pool.has(item.url))return;
    const controller=new AbortController();
    // Reconnect can return many approved segments at once. Admit the two
    // nearest first instead of starving the current clip and control traffic.
    const ticket={controller,item};
    ticket.ready=new Promise(resolve=>{ticket.resolve=resolve});
    this.speechDownloads.set(item.url,ticket);
    this.pumpSpeech();
  }
  pumpSpeech(){
    const tickets=[...this.speechDownloads.values()];
    let slots=2-tickets.filter(t=>t.running).length;
    for(const t of tickets.filter(t=>t.resolve&&!t.running).sort((a,b)=>a.item.sequence-b.item.sequence)){
      if(slots--<=0)break;
      t.running=true;
      this.fetchSpeech(t).then(blob=>{
        t.blob=blob;t.running=false;t.resolve(blob);t.resolve=null;
        if(!t.controller.signal.aborted)this.pumpSpeech();
      });
    }
  }
  async fetchSpeech({item,controller}){
    const signal=controller.signal;
    for(let attempt=0;attempt<2&&!signal.aborted;attempt++){
      const req=new AbortController(),cancel=()=>req.abort(),started=performance.now();
      signal.addEventListener('abort',cancel,{once:true});
      // An early GET is allowed to wait for the producer. Only count
      // inactivity after headers, never the duration of a moving download.
      let timer=setTimeout(cancel,30000),headers,bytes=0;
      try{
        const response=await fetch(item.url,{signal:req.signal});
        headers=performance.now();
        if(!response.ok)throw Error('HTTP '+response.status);
        let blob;
        if(response.body?.getReader){
          const reader=response.body.getReader(),chunks=[];
          for(;;){
            clearTimeout(timer);timer=setTimeout(cancel,4000);
            const {value,done}=await reader.read();
            if(done)break;
            chunks.push(value);bytes+=value.byteLength;
          }
          blob=new Blob(chunks,{type:'video/mp4'});
        }else blob=await response.blob();
        if(!blob.size||req.signal.aborted)return null;
        this.emit('speech_download',{sequence:item.sequence,bytes:blob.size,
          headers_ms:Math.round(headers-started),body_ms:Math.round(performance.now()-headers)});
        return blob;
      }catch(error){
        if(signal.aborted)return null;
        if(!attempt&&headers&&req.signal.aborted){
          this.emit('speech_retry',{sequence:item.sequence,bytes,reason:'body stalled'});
          continue;
        }
        // Preserve the native Range fallback on failed or corrupt media.
        this.emit('speech_fetch_failed',{sequence:item.sequence,message:error.message});
        return null;
      }finally{
        clearTimeout(timer);signal.removeEventListener('abort',cancel);
      }
    }
    return null;
  }
  cancelSpeechDownloads(){
    if(this.speechStream){
      this.speechStream.cancel();this.speechStream=null;
      if(this.current?.entry.stream&&!this.current.held)this.hold();
    }
    if(!this.speechDownloads)return;
    for(const ticket of this.speechDownloads.values()){
      ticket.controller.abort();ticket.resolve?.(null);
    }
    this.speechDownloads.clear();
  }
  checkStreamProgress(now){
    const current=this.current, entry=current?.entry, stall=entry?.stall;
    if(!stall||entry.stream!==this.speechStream||current.held||this.switching)return;
    const {video,item}=entry;
    if(video.ended||Math.abs(video.currentTime-stall.time)>.02){
      if(stall.repairAt!=null)this.emit('stream_repair',{sequence:item.sequence,
        stage:'progress',elapsed_ms:Math.round(now-stall.repairAt),t:video.currentTime});
      entry.stall=null;
      return;
    }
    // At a boundary, the video clock can stop just short of the next clip.
    // Don't treat ordinary starvation while waiting for its bytes as damage.
    const atEnd=this.mediaTime(current)>=item.duration-.1;
    const affected=atEnd?this.queue[0]:item;
    if(video.paused||video.seeking||document.hidden||item.revision!==this.revision||
       !affected||affected.revision!==this.revision||!(entry.stream.completed>=affected.sequence)){
      stall.since=null;
      return;
    }
    if(now-stall.last>500)stall.since=null;
    stall.last=now;
    stall.since??=now;
    if(now-stall.since<150)return;
    const ranges=video.buffered, buffered=[];
    let hole=false;
    for(let i=0;i<ranges.length;i++){
      if(i<6)buffered.push([ranges.start(i),ranges.end(i)]);
      // A/V starvation can stop the clock a few frames *before* the
      // buffered edge (71 ms in the recorded-packet Chrome reproduction).
      if(i>0&&Math.abs(video.currentTime-ranges.end(i-1))<.125&&
         ranges.start(i)-ranges.end(i-1)>.10&&ranges.start(i)<affected.streamOffset+affected.duration)hole=true;
    }
    if(stall.repairAt!=null){
      if(entry.stream.repairFailed!==affected.sequence&&now-stall.repairAt<350)return;
    }else if(hole&&window.ManagedMediaSource&&entry.stream.repairTail(affected.sequence)){
      // First try to preserve this clock and the rest of the answer.
      stall.repairAt=now;
      this.emit('stream_repair',{sequence:item.sequence,affected:affected.sequence,stage:'append',t:video.currentTime,buffered});
      return;
    }else if(!hole&&(atEnd||now-stall.since<1500))return;
    // A single managed-buffer hole should not force native element resets
    // for every subsequent answer. Retry on one new head only. If it fails
    // again, or the stall has no gap, keep the conservative native route.
    if(hole&&window.ManagedMediaSource&&!this.managedRetried)this.managedRetried=true;
    else this.streamStalled=true;
    this.recoverStream('playback stalled after append',{
      source:entry.stream.source.constructor.name,completed:entry.stream.completed,
      t:video.currentTime,rs:video.readyState,buffered,hole,affected:affected.sequence
    });
  }
  recoverStream(reason,details={}){
    const stream=this.speechStream;
    if(!stream)return;
    const stalled=reason==='playback stalled after append';
    const backup=stalled?stream.recent.get(this.current.item.sequence):null;
    if(stalled){
      // Already-approved successors won't get another generating event.
      // Reuse their completed bytes or start the native prefetch immediately.
      for(const next of this.queue){
        const bytes=stream.recent.get(next.sequence);
        if(bytes)this.cacheSpeech(next,bytes);
        else if(this.directAudio)this.downloadSpeech(next);
        else this.preload(next).catch(()=>{});
      }
    }
    this.emit('stream_fallback',{reason,...details,cached:!!backup,
      sequence:this.current?.entry.stream===stream?this.current.item.sequence:undefined});
    this.speechStream=null;stream.cancel();
    const entry=this.loadingEntry?.stream===stream?this.loadingEntry:
      this.current?.entry.stream===stream?this.current.entry:null;
    if(!entry)return;
    // A late continuation can fail on a detached SourceBuffer after
    // speech_end. The held frame still owns that entry, but the clip
    // was already acknowledged. Leave the next clip to the queue.
    if(this.current?.entry===entry&&(this.current.held||this.current.breath)){
      this.dispose(entry);
      return;
    }
    const item=entry.item;
    if(this.buffering)this.cancelPending();
    if(this.current?.entry===entry){
      // A seek to the exact end can cause native play() to restart at zero.
      item.startAt=Math.max(0,Math.min(this.mediaTime(this.current),item.duration-.04));
      this.queue.unshift(item);
      entry.video.pause();this.current.held=true;this.current.heldAt=performance.now();this.state='idle';
    }
    this.dispose(entry);
    if(!this.stopped&&!this.disconnected&&item.revision===this.revision)this.play(item,'speech',false,backup);
  }
  cacheSpeech(item,blob){
    this.speechDownloads.set(item.url,{controller:new AbortController(),blob,ready:Promise.resolve(blob)});
  }
  mediaTime(current){
    return current.entry.video.currentTime-(current.entry.stream?current.item.streamOffset:0);
  }
  async preload(item,download=null){
    if(this.pool.has(item.url))return this.pool.get(item.url).ready;
    const persistent=this.directAudio&&!item.kind;
    const video=persistent?(this.directVideo||(this.directVideo=this.makeVideo())):this.makeVideo();
    if(persistent&&video.h3Entry){
      const previous=video.h3Entry;
      this.pool.delete(previous.item.url);
      if(previous!==this.current?.entry)this.dispose(previous);
    }
    const entry={video,item,persistent,node:null,decodedAt:0};this.pool.set(item.url,entry);video.h3Entry=entry;
    // Readiness here means source assigned, NOT loadeddata. play() must be
    // invoked even if iOS never emits loadeddata during preload.
    entry.ready=(async()=>{
      if(item.continuous && item.kind==='h3idle' && item.audible===false){
        // Published MP4s are faststart with Range support. Let the decoder
        // consume the first GOP instead of blocking on a whole-file Blob.
        video.loop=false;
        video.src=item.url;
      }else if(item.kind){
        entry.download=new AbortController();
        const r=await fetch(item.url,{signal:entry.download.signal});if(!r.ok)throw Error('待机视频读取失败');
        const blob=await r.blob();
        // A cancelled download can finish after the same URL has been retried.
        if(entry.disposed||this.pool.get(item.url)!==entry)throw new DOMException('Idle discarded','AbortError');
        entry.download=null;
        entry.blobUrl=URL.createObjectURL(blob);video.src=entry.blobUrl;
        video.loop=!item.id;
      }
      else {
        video.loop=false;
        if(this.speechStream&&item.streamOffset===0){
          entry.stream=this.speechStream;
          try{entry.blobUrl=entry.stream.attach(video)}
          catch(error){
            entry.stream.cancel();entry.stream=null;this.speechStream=null;
            this.emit('stream_fallback',{sequence:item.sequence,reason:error.message});
          }
        }else if(download)entry.blobUrl=URL.createObjectURL(download);
        video.src=entry.blobUrl||item.url;
      }
      video.load();return entry;
    })();
    try{return await entry.ready}
    catch(error){this.dispose(entry);throw error}
  }
  dispose(entry){
    if(entry.disposed)return;
    entry.disposed=true;
    entry.stopRestore?.();
    if(entry.stream){
      entry.stream.cancel();
      if(entry.stream===this.speechStream)this.speechStream=null;
    }
    entry.download?.abort();
    if(this.pool.get(entry.item.url)===entry)this.pool.delete(entry.item.url);
    entry.node?.disconnect();
    if(entry.blobUrl)URL.revokeObjectURL(entry.blobUrl);
    if(!entry.persistent||(entry.item.kind==='h3idle'&&entry.video.h3Entry===entry)){
      entry.video.h3Entry=null;entry.video.pause();
      entry.video.removeAttribute('src');entry.video.load();
      if(!entry.persistent)entry.video.remove();
    }
  }
  discardIdle(item=this.dynamicIdle){
    if(!item)return;
    if(item===this.dynamicIdle)this.dynamicIdle=null;
    const entry=this.pool.get(item.url);
    if(entry&&entry!==this.current?.entry)this.dispose(entry);
    if(item.afterIdle)this.discardIdle(item.afterIdle);
  }
  interruptIdle(stopCurrent=false){
    // playIdle consumes dynamicIdle before play() confirms the new endpoint.
    // Cancel only that transition, never a speech startup on the same player.
    if(this.startingIdle){
      const item=this.startingIdle;
      this.cancelPending();
      this.discardIdle(item);
    }
    this.discardIdle();
    const current=this.current;
    if(current?.item.afterIdle){
      this.discardIdle(current.item.afterIdle);
      delete current.item.afterIdle;
    }
    if(stopCurrent&&current?.item.kind==='h3idle')this.hold();
  }
  async warmCharacter(cid){
    const entries=Object.values(this.assets).filter(a=>a.character===cid&&['breathe','listen'].includes(a.kind));
    const results=await Promise.allSettled(entries.map(a=>this.preload(a)));
    for(const r of results)if(r.status==='rejected')this.emit('asset_error',{message:r.reason.message});
    if(!results.some(r=>r.status==='fulfilled'))throw Error('待机画面暂时无法加载，请重试。');
  }
  restoreWaitFrames(current,preview){
    // Only the published sibling of this exact committed tail is eligible.
    // Seek silently in a detached element. Never replay speech or block input.
    if(!/^\/media\/[a-f0-9]{12}\/\d+\.tail\.png$/.test(preview))return;
    const video=document.createElement('video'),frames=[current.breath.frame];
    const controller=new AbortController();
    video.muted=true;video.preload='auto';video.playsInline=true;
    const finish=()=>{
      clearTimeout(timer);
      current.entry.stopRestore=null;
      controller.abort();
      if(video.src.startsWith('blob:'))URL.revokeObjectURL(video.src);
      video.onloadedmetadata=video.onseeked=video.onerror=null;
      video.removeAttribute('src');video.load();
      if(this.current===current&&!this.stopped&&frames.length>=3)
        current.motion={frames,offset:0,direction:1};
    };
    const timer=setTimeout(finish,2500);
    current.entry.stopRestore=finish;
    const seek=()=>{
      const target=video.duration-frames.length/16;
      if(!(target>0)||frames.length>=16||this.current!==current)return finish();
      video.currentTime=target;
    };
    video.onloadedmetadata=seek;
    video.onerror=finish;
    video.onseeked=()=>{
      if(video.readyState<2||this.current!==current||video.videoWidth!==this.scene.width||
         video.videoHeight!==this.scene.height)return finish();
      const frame=document.createElement('canvas');
      frame.width=video.videoWidth;frame.height=video.videoHeight;
      frame.getContext('2d',{alpha:false}).drawImage(video,0,0);
      frames.unshift(frame);
      seek();
    };
    // A URL without HTTP Range support may silently seek to the same
    // keyframe each time. Work from a seekable local copy of this short clip.
    fetch(preview.replace(/\.tail\.png$/,'.mp4'),{signal:controller.signal})
      .then(r=>r.ok?r.blob():null).then(blob=>{
        if(controller.signal.aborted)return;
        if(!blob)return finish();
        video.src=URL.createObjectURL(blob);
      }).catch(()=>{if(!controller.signal.aborted)finish()});
  }
  async setCharacter(cid,preview=null,version=0,world=false,scene=false){
    const changed=this.character!==cid;this.character=cid;
    if(changed){this.interrupted=null;this.cancelSpeechDownloads();this.lastEndpoint=null;this.discardIdle();this.queue=[];this.drained=false;this.startedReply=false;this.cancelPending();this.releaseCurrent()}
    if(world&&this.current&&this.current.item.shot_version!==version){
      this.discardIdle();this.lastEndpoint=null;this.releaseCurrent();
    }
    if(preview&&!this.current){
      const image=new Image();
      image.src=preview;
      try{
        await image.decode();
        if(this.stopped||cid!==this.character||this.current)return;
        this.resizeScene(image.naturalWidth,image.naturalHeight);
        this.sc.drawImage(image,0,0);
        this.canvas.style.visibility='visible';
        this.hasFrame=true;
        const item={kind:'tail-breathe',character:cid,url:preview,shot_version:version,world_shot:world,scene_shot:scene};
        const entry={item,video:this.makeVideo()};
        this.current={item,entry,state:'idle',started:performance.now()};
        this.captureBreath(this.current);
        if(this.smooth)this.restoreWaitFrames(this.current,preview);
      }catch(error){this.emit('asset_error',{message:error.message})}
    }
    if(world){
      // No legacy chat loop while rebuilding an untrusted/missing world tail.
      // Keep idle prefetch eligible even on an initial preview decode failure.
      if(!this.current){
        this.sc.clearRect(0,0,this.scene.width,this.scene.height);
        const item={kind:'tail-breathe',character:cid,shot_version:version};
        this.current={item,entry:{item,video:this.makeVideo()},state:'idle',started:performance.now()};
        this.captureBreath(this.current);
      }
      return;
    }
    if(this.current&&preview)return;
    await this.warmCharacter(cid);
    if(cid===this.character&&!this.current)this.playIdle().catch(e=>this.emit('player_error',{message:e.message}));
  }
  cancelPending(){
    if(!this.buffering&&!this.switching)return;
    this.playGeneration++;this.loadingEntry?.cancelWait?.();this.loadingEntry?.video.pause();
    this.loadingEntry=null;this.startingIdle=null;this.buffering=null;this.switching=false;this.failedItem=null;
    this.state=this.current?.held?'idle':this.current?.state||'idle';this.emit('speech_gate',{blocked:false});
  }
  beginRevision(revision,{reset=false,carry=false}={}){
    // SSE and the HTTP/voice acknowledgement may arrive in either order.
    // Re-observing the same revision must not cancel its queued or loading video.
    if(!reset&&revision===this.revision)return;
    this.interrupted=null;
    this.cancelSpeechDownloads();
    this.emit('player_revision',{previous:this.revision,next:revision,reset});
    if((this.buffering||this.current)&&(!carry||!this.startingIdle?.continuous))this.cancelPending();
    if(!carry)this.discardIdle();
    this.revision=revision;this.lastSequence=0;this.queue=[];this.drained=false;this.startedReply=false;this.thinking=true;
  }
  releaseCurrent(){
    const entry=this.current?.entry;
    entry?.stopRestore?.();
    entry?.video.pause();
    this.current=null;
    this.state='idle';
    this.emit('speech_gate',{blocked:false});
  }
  setDisconnected(value){
    if(this.disconnected===value)return;
    this.disconnected=value;
    if(value){
      // EventSource has already advanced its cursor for queued segments.
      // Pause immediately, but don't acknowledge an interrupted clip as ended.
      const current=this.current, pending=this.loadingEntry;
      const items=this.queue.slice();
      if(current?.state==='speech'&&!current.held&&!current.entry.video.ended&&
         current.item.revision===this.revision){
        current.entry.video.pause();
        current.held=true;current.heldAt=performance.now();this.state='idle';
        const startAt=Math.max(0,this.mediaTime(current));
        items.unshift({...current.item,startAt});
        this.emit('speech_gate',{blocked:false});
      }
      const cached=new Map();
      for(const item of items.slice(0,4)){
        const blob=this.speechStream?.recent.get(item.sequence)||this.speechDownloads.get(item.url)?.blob;
        if(blob&&blob.size<=1048576)cached.set(item.url,blob);
      }
      this.interrupted=items.length?{revision:this.revision,items,cached}:null;
      if(items.length)this.emit('speech_interrupted',{revision:this.revision,sequence:items[0].sequence,
        position:items[0].startAt||0,count:items.length});
      this.cancelSpeechDownloads();this.cancelPending();this.queue=[];this.thinking=true;this.hold();
      if(pending?.stream)this.dispose(pending);
      if(current?.entry.stream)this.dispose(current.entry);
      return;
    }
    // The connection owner checked the session snapshot before service-up.
    // A changed session/revision, explicit stop or hangup clears the snapshot.
    const saved=this.interrupted;this.interrupted=null;
    if(!saved||this.stopped||saved.revision!==this.revision)return;
    this.queue=saved.items;
    for(const item of this.queue){
      const blob=saved.cached.get(item.url);
      if(blob)this.cacheSpeech(item,blob);
    }
    const [first,...rest]=this.queue;
    this.emit('speech_resumed',{revision:this.revision,sequence:first.sequence,
      position:first.startAt||0,count:this.queue.length});
    this.play(first,'speech');
    if(this.directAudio)for(const item of rest)this.downloadSpeech(item);
  }
  setListening(value){
    this.listen=value;
    if(!this.switching&&(this.current?.held||this.current?.state==='idle')){
      this.state=value?'listening':this.thinking?'thinking':'idle';
      if(value&&this.current.item.kind!=='listen'&&!this.current.item.continuous)this.playIdle();
    }
  }
  hold(){
    const current=this.current;
    if(!current||current.held)return;
    current.entry.video.pause();
    current.held=true;current.heldAt=performance.now();
    this.state=this.listen?'listening':this.thinking?'thinking':'idle';
    this.emit('speech_gate',{blocked:false});
    if(current.state==='speech')this.endSpeech(current);
  }
  endSpeech(current){
    this.emit('speech_end',{sequence:current.item.sequence,revision:current.item.revision,
      final_segment:current.item.final_segment,media_time:this.mediaTime(current),
      last_sound_ms:current.lastSoundAt});
  }
  async playIdle(){
    if(this.stopped)return;
    if(this.disconnected||this.switching||this.queue.length)return;
    const current=this.current;
    if(current?.state==='speech'&&!current.held)return;
    // A voice acknowledgement can arrive with a decoded successor in hand.
    // Leave the current silent clip on the clock until natural end or speech.
    if(current?.item.continuous&&!current.held&&!current.breath)return;
    let item;
    if((!this.thinking&&!this.listen)||this.dynamicIdle?.continuous){
      item=current?.item.afterIdle||this.dynamicIdle;
      if(item&&(item.parent!==this.lastEndpoint||item.character!==this.character||
          (item.shot_version&&item.shot_version!==current?.item.shot_version))){
        this.discardIdle(item);item=null;
      }
    }
    // A missing, late or cancelled GPU beat never owns the playback clock.
    // Stock loops are only for the initial scene.
    if(item)this.dynamicIdle=null;
    else if(current?.item.sequence||current?.item.id||current?.breath){
      // Never cross back to the library once a live shot owns the scene.
      if(!current.held)return;
      const breath=this.captureBreath(current);
      const item={kind:'tail-breathe',character:this.character,id:current.item.id,shot_version:current.item.shot_version,world_shot:current.item.world_shot,scene_shot:current.item.scene_shot};
      this.current={entry:current.entry,item,state:'idle',started:breath.start,breath,motion:current.motion};
      this.state=this.listen?'listening':this.thinking?'thinking':'idle';
      this.emit('clip_start',{kind:'idle',motion:item.kind,character:this.character,parent:this.lastEndpoint});
      return;
    }else item=this.localMotion();
    if(!item||(!current?.held&&current?.item===item))return;
    await this.play(item,'idle');
  }
  localMotion(){
    const order=this.listen?['listen','breathe']:['breathe','listen'];
    return order.map(kind=>this.assets[this.character+'/'+kind]).find(item=>{
      const entry=item&&this.pool.get(item.url);
      return entry&&!entry.mediaError;
    });
  }
  // Save decoded pictures, never audio or overlays. A user can speak just
  // before ended, so start before input. Bound memory to 18 x 192k pixels.
  rememberWorld(current){
    const {item,entry}=current;
    if(!(this.smooth||item?.world_shot||item?.scene_shot)||current.fadeMs||(!item.sequence&&item.kind!=='h3idle'))return;
    const time=this.mediaTime(current);
    if(item.kind==='h3idle'&&item.duration-time>1.5)return;
    const stamp=entry.decodedAt||Math.floor(time*16);
    const motion=current.motion??={frames:[],offset:0,direction:1};
    if(stamp===motion.stamp||(item.sequence&&time-motion.time<.045))return;
    motion.stamp=stamp;motion.time=time;
    const frames=motion.frames;
    // Reuse canvas storage across clips. Only the current clip's frames
    // are reachable by drawWait, and the previous fade has already ended.
    const pool=this.worldFrames??=[];
    const frame=frames.length===18?frames.shift():(pool[frames.length]??=document.createElement('canvas'));
    const scale=Math.min(1,Math.sqrt(192000/(this.scene.width*this.scene.height)));
    const w=Math.round(this.scene.width*scale),h=Math.round(this.scene.height*scale);
    if(frame.width!==w||frame.height!==h){frame.width=w;frame.height=h}
    frame.getContext('2d',{alpha:false}).drawImage(this.scene,0,0,frame.width,frame.height);
    frames.push(frame);
  }
  drawWait(current,now){
    const m=current.motion;
    if(!m||m.frames.length<3||this.disconnected||
       !(this.worldWaiting||this.listen||this.buffering||this.queue.length))return false;
    // Reflect at both ends instead of jumping from the tail to the head.
    // While the incoming file buffers, return towards the chosen endpoint.
    const last=m.frames.length-1;
    if(!m.at){
      m.at=now;
      this.emit('world_wait_loop',{parent:this.lastEndpoint,frames:last+1});
    }
    const finishing=!!this.buffering;
    const interval=finishing&&m.offset>4?24:1000/16;
    if(now-m.at>=interval){
      m.at+=interval*Math.floor((now-m.at)/interval);
      if(m.offset>=(finishing?Math.min(4,last):last))m.direction=-1;
      if(!m.offset)m.direction=1;
      m.offset+=m.direction;
    }
    const frame=m.offset===0&&current.breath?current.breath.frame:m.frames[last-m.offset];
    this.sc.drawImage(frame,0,0,this.scene.width,this.scene.height);
    return true;
  }
  captureBreath(current){
    if(current.breath)return current.breath;
    const frame=document.createElement('canvas');
    frame.width=this.scene.width;frame.height=this.scene.height;
    frame.getContext('2d',{alpha:false}).drawImage(this.scene,0,0);
    return current.breath={frame,start:performance.now()};
  }
  drawBreath({frame,start},now){
    // Displace from the immutable last displayed frame, never from a prior
    // deformation. Fixed edges, slight head lift and a fuller shoulder rise.
    const {width:w,height:h}=frame,ctx=this.sc;
    // Match the source cadence even on a 120 Hz display.
    const t=Math.floor(Math.max(0,now-start)*24/1000)/24;
    const lift=(1-Math.cos(t*1.72))*.5;
    const nod=Math.sin(t*3.2)*.8;
    const points=[[0,0],[.14,2.1*lift+nod],[.53,2.1*lift+nod],[.68,4.2*lift],[1,0]];
    for(let i=1;i<points.length;i++){
      const [a,da]=points[i-1],[b,db]=points[i];
      const y=Math.round(h*a),height=Math.round(h*b)-y;
      ctx.save();ctx.beginPath();ctx.rect(0,y,w,height);ctx.clip();
      ctx.translate(0,y);ctx.scale(1,height/(height+db-da));
      ctx.drawImage(frame,0,-y-da);ctx.restore();
    }
  }
  showStandby(now){
    if(this.current.item.sequence||this.current.item.id||this.current.breath){
      this.drawBreath(this.captureBreath(this.current),now);return;
    }
    // A continuation can already be queued while the network is still
    // delivering its MP4. Keep speech ownership and its queue untouched.
    if(!this.standby){
      const item=this.localMotion();
      const entry=item&&this.pool.get(item.url);
      if(!entry||entry===this.loadingEntry)return;
      this.outCtx.drawImage(this.scene,0,0);
      this.standby={entry,fadeMs:320};
      entry.video.play()?.catch(()=>{});
      this.emit('held_visual_fallback',{motion:item.kind});
    }
    this.present(this.standby,now);
  }
  clearStandby(next){
    if(this.standby&&this.standby.entry!==next)this.standby.entry.video.pause();
    this.standby=null;
  }
  hangup(){
    this.streamStalled=false;this.managedRetried=false;
    this.interrupted=null;
    this.cancelSpeechDownloads();
    this.stopped=true;
    cancelAnimationFrame(this.animation);
    this.cancelPending();this.playGeneration++;
    this.queue=[];this.discardIdle();this.thinking=false;this.listen=false;
    this.releaseCurrent();this.lastEndpoint=null;this.standby=null;this.worldFrames=null;
    for(const entry of [...this.pool.values()]){
      entry.video.pause();
      if(entry.persistent){entry.video.removeAttribute('src');entry.video.load()}
      this.dispose(entry);
    }
    this.directVideo?.pause();
    this.autoplayVideo?.remove();this.autoplayVideo=null;
    this.audio?.suspend().catch(()=>{});
  }
  resumeCall(){
    if(!this.stopped)return;
    this.stopped=false;
    this.animation=requestAnimationFrame(t=>this.tick(t));
    // attachCall restores the committed preview before starting idle playback.
  }
  stopPlayback(){
    this.interrupted=null;
    this.cancelSpeechDownloads();
    this.cancelPending();this.queue=[];this.discardIdle();
    this.thinking=false;this.listen=false;this.hold();this.state='idle';this.playIdle();
  }
  async acknowledge(){
    this.caption='正在想怎么回答你。';this.thinking=true;await this.playIdle();
  }
  async enqueue(item){
    if(this.stopped||this.disconnected)return;
    this.emit('enqueue_received',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,url:item.url,state:this.state});
    if((item.revision===this.revision&&item.sequence<=this.lastSequence)||
       this.queue.some(x=>x.sequence===item.sequence&&x.revision===item.revision)||
       (this.current?.item.sequence===item.sequence&&this.current?.item.revision===item.revision)){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'duplicate'});return;}
    if(item.revision!==this.revision){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'revision_mismatch'});return;}
    if(!this.dynamicIdle?.waitBridge||this.dynamicIdle.id!==item.idle_parent)this.discardIdle();
    if(item.final_segment)this.drained=true;
    if(!item.staged){
      if(this.speechStream&&!this.speechStream.sealed)this.speechStream.enqueue(item);
      else if(this.directAudio){
        if(item.role==='continuation')this.prepareSegment(item);
      }else this.preload(item).catch(e=>this.emit('player_error',{message:e.message}));
    }
    if(this.unlocked)this.resumeOutput();
    this.queue.push(item);this.queue.sort((a,b)=>a.sequence-b.sequence);this.emit('buffered',{sequence:item.sequence,buffer_count:this.queue.length});
    if(this.switching&&!this.buffering&&this.state!=='speech'&&!this.startingIdle?.waitBridge)this.cancelPending();
    // Start the first available file immediately; do not wait for continuation.
    if(this.state!=='speech'&&!this.switching&&!this.disconnected){
      await this.play(this.queue[0],'speech');
    }
  }
  async play(item,state,force=false,backup=null){
    if(this.stopped)return;
    // Follow only the exact silent parent chosen for this turn. A
    // stalled or failed element must never hold the queue indefinitely.
    const parent=this.current;
    if(state==='speech'&&item.idle_parent&&parent){
      const v=parent.entry.video;
      const playing=!parent.held&&!parent.breath&&!v.ended&&!v.error&&!v.paused&&
        performance.now()-parent.started<(parent.item.duration+.5)*1000;
      if(this.dynamicIdle?.waitBridge&&this.dynamicIdle.id===item.idle_parent){
        if(playing)return;
        const child=this.dynamicIdle;this.dynamicIdle=null;
        return this.play(child,'idle');
      }
      if(parent.item.id===item.idle_parent){
        if(playing){
          if(parent.item.waitBridge&&v.playbackRate===1)v.playbackRate=1.25;
          return;
        }
        // enqueue can beat tick's ended handler. Keep moving even if
        // the MP4 is still downloading after the parent finishes.
        if(v.ended&&parent.motion&&!parent.breath)this.captureBreath(parent);
      }
    }
    if(this.unlocked)this.resumeOutput();
    if(this.switching&&!force){if(state==='speech')this.emit('play_deferred',{sequence:item.sequence,reason:'transition_in_progress'});return;}
    this.switching=true;
    this.startingIdle=state==='idle'&&item.kind==='h3idle'?item:null;
    if(state==='speech'&&this.current?.item.audible)this.hold();
    if(state==='speech'||item.audible)this.emit('speech_gate',{blocked:true});
    const generation=++this.playGeneration;
    if(state==='speech'){
      this.buffering={item,generation,started:performance.now()};this.state='buffering';
      this.emit('preparing',{sequence:item.sequence,revision:item.revision});
    }
    try{
      const ticket=this.speechDownloads.get(item.url);
      let download=backup;
      if(ticket){
        download=await ticket.ready;
        if(generation!==this.playGeneration||this.speechDownloads.get(item.url)!==ticket)return;
        this.speechDownloads.delete(item.url);
      }
      const entry=await this.preload(item,download);
      if(generation!==this.playGeneration){this.emit('play_abandoned',{sequence:item.sequence,reason:'superseded_before_source_ready'});return;}
      // Reuse the one autoplay preview until interaction. It never carries speech.
      // Safari plays audible idle clips on its gesture-authorized speech element.
      const video=state==='idle'&&this.beforeInteraction?this.autoplayVideo:
        this.directAudio&&item.audible&&entry.blobUrl?this.directVideo:null;
      if(video&&entry.video!==video){
        const previous=video.h3Entry;
        const {loop,src}=entry.video;
        entry.video.h3Entry=null;entry.video.remove();entry.video=video;entry.persistent=true;
        video.h3Entry=entry;video.loop=loop;video.src=src;video.load();
        if(previous)this.dispose(previous);
      }
      this.loadingEntry=entry;
      if(state==='speech'&&item.revision!==this.revision){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'revision_changed_before_play'});return;}
      const from=this.current;
      if(entry.stream){
        await entry.stream.ready;
        if(generation!==this.playGeneration)return;
      }
      if(!entry.stream&&(!entry.video.loop||entry.video.ended)){
        // The analyser timestamp belongs to the native clip. A 107-frame
        // head is retimed to 100 frames. Leave a generous speech pre-roll.
        const onset=(item.quiet_lead_s||0)*(item.native_frames?item.frames/item.native_frames:1);
        // Normally leave time for the next render. Spend any excess quiet
        // lead only if the first audible block would otherwise arrive late.
        const elapsed=item.role==='head'&&this.inputAt?(performance.now()-this.inputAt)/1000:0;
        const limit=item.final_segment&&!item.outfit_only?2.5:Math.max(0,elapsed+onset-5.95);
        const preRoll=item.role==='continuation' ? 0.14 : 0.18;
        // A short head may have a long quiet lead. Seeking through it
        // consumes the time needed by the successor on a single GPU.
        const runway=item.continuousHead?Math.max(0,item.duration-3.80):limit;
        const trim=state==='speech'&&!item.world_shot&&!item.scene_shot?Math.max(0,Math.min(onset-preRoll,limit,runway)):0;
        // A zero seek can invalidate a staged first frame and fire waiting.
        if(!item.staged||item.startAt!=null||entry.video.currentTime!==0)
          entry.video.currentTime=item.startAt??(item.staged?0:trim);
      }
      // A hot local file may have no buffering interval. Allow up to
      // 240 ms to finish the return; never seek or restart audible media.
      if(state==='speech'&&from?.motion?.at&&from.motion.offset>4&&entry.video.readyState>=2){
        await new Promise(resolve=>setTimeout(resolve,Math.min(240,(from.motion.offset-4)*24)));
        if(generation!==this.playGeneration)return;
      }
      await new Promise((resolve,reject)=>{
        const video=entry.video,start=video.currentTime;
        let interval,timer;
        const cleanup=()=>{clearInterval(interval);clearTimeout(timer);video.removeEventListener('playing',playing);video.removeEventListener('canplay',check);video.removeEventListener('timeupdate',check);video.removeEventListener('error',failed);entry.cancelWait=null;entry.retryPlay=null};
        const finish=()=>{cleanup();resolve()};
        const playing=()=>{if(!video.paused&&video.readyState>=2)finish()};
        const failed=()=>{cleanup();reject(Error('视频暂时无法读取，可以停止后再试。'))};
        const check=()=>{if(generation!==this.playGeneration||(!video.paused&&video.readyState>=2&&video.currentTime>start+.01))finish();else if(entry.mediaError)failed()};
        video.addEventListener('playing',playing);video.addEventListener('canplay',check);video.addEventListener('timeupdate',check);video.addEventListener('error',failed);entry.cancelWait=finish;
        interval=setInterval(check,80);
        timer=setTimeout(()=>this.emit('buffer_slow',{sequence:item.sequence,message:'缓冲较慢，正在继续加载。'}),15000);
        // Some Safari versions never settle play() even after playing fires.
        // A slow buffer must keep the queued reply and the current moving visual.
        const attempt=()=>{
          entry.retryPlay=null;
          video.play()?.catch(err=>{
            if(generation!==this.playGeneration||!entry.cancelWait)return;
            // Only a rejected, pre-gesture preview may need muted autoplay.
            if(err.name==='NotAllowedError'&&state==='idle'&&this.beforeInteraction&&!this.autoplayVideo){
              this.autoplayVideo=video;entry.persistent=true;
              video.muted=true;
              return attempt();
            }
            if(err.name==='NotAllowedError'||err.name==='AbortError'){
              entry.retryPlay=attempt;
              clearTimeout(timer);
              return;
            }
            cleanup();reject(Error('视频播放暂时未完成。'));
          });
        };
        attempt();
      });
      if(generation!==this.playGeneration)return;
      if(from&&from.entry.video!==entry.video)from.entry.video.pause();
      // Safari keeps direct element audio. Other browsers can attach an analyser
      // only AFTER direct playback succeeded; this is never a playback precondition.
      if(!this.directAudio&&(state==='speech'||item.audible)&&this.audio){try{this.connect(entry)}catch(e){this.emit('audio_route',{route:'direct',message:'继续使用直接播放'})}}
      if(state==='speech'){this.queue=this.queue.filter(x=>x!==item);this.buffering=null;this.failedItem=null;this.lastSequence=item.sequence}
      const bridged=!!this.standby;
      this.clearStandby(entry);
      const now=performance.now();this.current={entry,item,state,started:now};
      this.startingIdle=null;
      this.state=state==='idle'?(this.listen?'listening':this.thinking?'thinking':'idle'):state;
      this.lastEndpoint=item.id||(item.sequence?'speech:'+item.sequence:null);
      if(from&&from.entry!==entry&&(from.item.sequence||from.item.id||from.breath)){
        this.dispose(from.entry);
      }
      if(this.hasFrame){
        const tail=from?.motion?.at&&from.breath?.frame;
        this.outCtx.drawImage(tail||this.scene,0,0);
        if(tail&&from.motion.offset)this.current.returning=from.motion;
        this.current.fadeMs=state==='speech'?(from?.state==='speech'&&!bridged?120:240):340;
      }
      this.boundaryPending={from:from?.item.sequence||from?.item.kind||'initial',to:item.sequence||item.kind,
        from_character:from?.item.character,to_character:item.character,state,at_ms:now,
        peak_mae:0,peak_pixel:0,luma_peak:0,samples:0};
      this.emit('clip_start',{kind:state,motion:item.kind,sequence:item.sequence,character:item.character,
        revision:item.revision,duration:item.duration,media_time:entry.video.currentTime,id:item.id,beat:item.beat,audible:!!item.audible});
      if(state==='speech'){this.caption=item.text;this.startedReply=true;this.thinking=true}
      else if(state!=='ack')this.caption=this.listen?'我在听，你慢慢说。':this.thinking?'让我想一想…':'想聊些什么？';
    }catch(e){
      if(generation!==this.playGeneration)return;
      if(this.loadingEntry?.stream){this.loadingEntry.stream.fail(e.message);return}
      if(state==='speech'&&this.loadingEntry?.blobUrl){
        // Some WebKit ports decode HTTP Range video but reject Blob URLs.
        this.emit('stream_fallback',{reason:'blob unavailable',sequence:item.sequence});
        this.dispose(this.loadingEntry);this.loadingEntry=null;
        return this.play(item,state,true);
      }
      this.failedItem=item.url;
      if(state==='speech'){
        this.buffering=null;this.queue=this.queue.filter(x=>x!==item);
        this.thinking=false;this.state='idle';
      }
      this.emit('speech_gate',{blocked:false});
      this.emit('player_error',{message:e.message,sequence:item.sequence,revision:item.revision});
    }
    finally{if(generation===this.playGeneration){this.switching=false;this.loadingEntry=null;this.startingIdle=null}}
  }
  resizeScene(width,height){
    if(this.scene.width===width && this.scene.height===height){
      if(!this.hasFrame)this.canvas.parentElement?.style.setProperty('--video-ratio',String(width/height));
      return false;
    }
    for(const surface of [this.canvas,this.scene,this.outgoing]){
      surface.width=width;surface.height=height;
    }
    this.canvas.parentElement?.style.setProperty('--video-ratio',String(width/height));
    this.previousPixels=null;
    return true;
  }
  present(current,now){
    const v=current.entry.video;
    if(v.readyState<2||v.seeking||!v.videoWidth||!v.videoHeight||v.h3Entry!==current.entry)return false;
    // Different geometries cannot share the outgoing dissolve buffer.
    if(this.resizeScene(v.videoWidth,v.videoHeight))current.fadeMs=0;
    this.sc.drawImage(v,0,0);
    // Start the dissolve at the first drawable frame, independent of play()
    // latency. Only the incoming element owns the audio clock.
    if(current.fadeMs){
      current.fadeStart??=now;
      const t=Math.min(1,(now-current.fadeStart)/current.fadeMs);
      this.sc.globalAlpha=1-t*t*(3-2*t);
      // Finish any remaining forward frames under the existing dissolve,
      // reaching the exact saved tail before the midpoint. The incoming
      // speech clock never waits for another loop or seeks past frame zero.
      const m=current.returning;
      const distance=m?Math.round(m.offset*Math.max(0,1-2*t)):0;
      const source=distance?m.frames[m.frames.length-1-distance]:this.outgoing;
      this.sc.drawImage(source,0,0,this.scene.width,this.scene.height);
      if(!distance)current.returning=null;
      this.sc.globalAlpha=1;
      if(t===1)current.fadeMs=0;
      if(t===0)return false;
    }
    this.rememberWorld(current);
    if(!this.hasFrame)this.canvas.style.visibility='visible';
    this.hasFrame=true;
    return true;
  }
  advanceStream(now){
    const previous=this.current,item=this.queue[0];
    if(!previous?.entry.stream||previous.held||!item||this.switching||
       previous.entry.stream!==this.speechStream||item.revision!==this.revision||
       !(this.speechStream.playable>=item.sequence&&previous.entry.video.currentTime>=item.streamOffset))return;
    const entry=previous.entry;
    entry.stream.recent.delete(previous.item.sequence);
    this.endSpeech(previous);
    this.queue.shift();
    this.pool.delete(previous.item.url);
    entry.item=item;this.pool.set(item.url,entry);
    this.current={entry,item,state:'speech',started:now};
    this.outCtx.drawImage(this.scene,0,0);
    this.current.fadeMs=120;
    this.lastEndpoint='speech:'+item.sequence;this.lastSequence=item.sequence;
    this.caption=item.text;
    this.boundaryPending={from:previous.item.sequence,to:item.sequence,state:'speech',
      from_character:previous.item.character,to_character:item.character,at_ms:now,
      peak_mae:0,peak_pixel:0,luma_peak:0,samples:0};
    this.emit('clip_start',{kind:'speech',sequence:item.sequence,character:item.character,
      revision:item.revision,duration:item.duration,media_time:this.mediaTime(this.current),stream:true});
  }
  tick(now){
    if(this.stopped)return;
    if(this.speechStream){
      this.advanceStream(now);
      this.checkStreamProgress(now);
    }
    if(this.queue.length&&this.state!=='speech'&&!this.switching&&!this.disconnected&&this.failedItem!==this.queue[0].url)this.play(this.queue[0],'speech');
    const current=this.current;
    let presented=false;
    const shouldAdvance=current&&!current.breath&&!current.held&&!this.switching&&
      (current.ended||current.entry.video.ended);
    const moving=(current?.breath||current?.held)&&this.drawWait(current,now);
    if(current?.breath&&!current.held){
      if(!moving)this.drawBreath(current.breath,now);
    }else if(current&&!current.held){
      const v=current.entry.video;
      if(current.state==='speech'&&this.unlocked&&!this.disconnected&&this.audio?.state==='running'){
        const analyser=current.entry.analyser,samples=current.entry.audioSamples;
        if(analyser)analyser.getFloatTimeDomainData(samples);
        const rms=samples?Math.sqrt(samples.reduce((s,x)=>s+x*x,0)/samples.length):0;
        if(rms>.008)current.lastSoundAt=now;
        if(rms>.008&&!current.sounded){current.sounded=true;this.emit('first_sound',{kind:current.state,sequence:current.item.sequence,
          at_ms:now,method:'current clip WebAudio analyser RMS > 0.008',rms,media_time:this.mediaTime(current),
          output_latency_s:(this.audio.baseLatency||0)+(this.audio.outputLatency||0)});}
      }
      presented=this.present(current,now);
    }else if(!moving&&current?.held&&now-current.heldAt>70){
      this.showStandby(now);
    }
    // Measurements use the character image only, BEFORE text/clock overlays.
    if(this.hasFrame&&now-this.lastSample>=25){
      const fallback=!!(current?.held||current?.breath||this.standby);
      if(fallback&&this.recording)this.fallbackSeconds+=(now-this.lastSample)/1000;
      this.measure(now,fallback);this.lastSample=now}
    if(this.hasFrame)this.ctx.drawImage(this.scene,0,0);
    if(presented&&current.state==='speech'&&!current.firstFrame){
      current.firstFrame=true;this.emit('first_frame',{sequence:current.item.sequence,at_ms:now,
        media_time:this.mediaTime(current),method:'requestAnimationFrame canvas draw'});
    }
    if(shouldAdvance&&current===this.current){
      if(current.state==='speech'&&current.item.revision===this.revision&&
          (current.item.final_segment??this.drained)&&!this.queue.length)this.thinking=false;
      this.hold();
      if(this.queue.length&&!this.disconnected)this.play(this.queue[0],'speech');
    }
    if(current&&!this.switching&&!this.disconnected&&!this.queue.length&&
       (current.held||((current.breath||current.entry.video.loop)&&this.dynamicIdle&&(this.dynamicIdle.continuous||!this.thinking&&!this.listen))))this.playIdle();
    if(now-this.lastHeartbeat>1000){
      this.emit('heartbeat',{state:this.state,sequence:current?.item.sequence,character:current?.item.character,
        buffer_s:this.queue.reduce((a,c)=>a+c.duration,0),max_static_s:this.maxStatic,
        fallback_seconds:this.fallbackSeconds,media_time:current?.entry.video.currentTime||0});
      this.lastHeartbeat=now;
    }
    this.animation=requestAnimationFrame(t=>this.tick(t));
  }
  measure(now,fallback){
    this.sctx.drawImage(this.scene,0,0,96,64);const pixels=this.sctx.getImageData(0,0,96,64).data;
    if(this.previousPixels){
      let sum=0,peak=0,lumA=0,lumB=0;
      for(let i=0;i<pixels.length;i+=4)for(let k=0;k<3;k++){
        const d=Math.abs(pixels[i+k]-this.previousPixels[i+k]);sum+=d;peak=Math.max(peak,d);lumA+=pixels[i+k];lumB+=this.previousPixels[i+k];
      }
      const count=pixels.length/4*3,diff=sum/count/255;
      if(diff>.0004)this.stillAt=now;
      this.maxStatic=Math.max(this.maxStatic,(now-this.stillAt)/1000);
      if(this.recording)this.motionSamples.push({ms:now-this.recording.started,mae:diff,fallback,state:this.state});
      if(this.boundaryPending){const b=this.boundaryPending;b.peak_mae=Math.max(b.peak_mae,diff);b.peak_pixel=Math.max(b.peak_pixel,peak);b.luma_peak=Math.max(b.luma_peak,Math.abs(lumA-lumB)/count/255);b.samples++;
        if(now-b.at_ms>=650){this.boundaryLog.push(b);this.emit('boundary',b);this.boundaryPending=null}}
    }else this.stillAt=now;
    this.previousPixels=new Uint8ClampedArray(pixels);
  }
  async startRecording(){
    await this.unlock();this.motionSamples=[];this.boundaryLog=[];this.maxStatic=0;this.stillAt=performance.now();this.fallbackSeconds=0;
    const stream=this.canvas.captureStream(30);for(const track of this.recordDest?.stream.getAudioTracks()||[])stream.addTrack(track);
    const mime=['video/webm;codecs=vp9,opus','video/webm;codecs=vp8,opus'].find(t=>MediaRecorder.isTypeSupported(t));
    const recorder=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:2500000});
    const chunks=[];recorder.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
    this.recording={recorder,chunks,started:performance.now()};recorder.start(1000);
    this.emit('recording_start',{mime,audio_captured:!!this.recordDest});
  }
  async stopRecording(name){
    const r=this.recording;if(!r)return;
    const duration=(performance.now()-r.started)/1000;
    await new Promise(resolve=>{r.recorder.onstop=resolve;r.recorder.stop()});this.recording=null;
    const blob=new Blob(r.chunks,{type:r.recorder.mimeType});
    const report={duration_s:duration,max_static_s:this.maxStatic,fallback_seconds:this.fallbackSeconds,
      boundaries:this.boundaryLog,motion_samples:this.motionSamples,source:'Live browser canvas + Web Audio; no offline concatenation'};
    await fetch(`/api/evidence/${name}.webm`,{method:'POST',body:blob});
    await fetch(`/api/evidence/${name}.json`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(report)});
    this.emit('recording_saved',{name,duration_s:duration,bytes:blob.size,max_static_s:this.maxStatic});return report;
  }
  async snapshot(name){const blob=await new Promise(resolve=>this.canvas.toBlob(resolve,'image/png'));await fetch(`/api/evidence/${name}.png`,{method:'POST',body:blob})}
}

