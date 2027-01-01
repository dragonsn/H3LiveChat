import {SpeechStream} from './speech-stream.js?v=20270101-live5';
const silentIdle=item=>item?.kind==='h3idle'&&item.audible===false;
const dialogueIdle=item=>item?.dialogue_idle===true&&!item.world_shot&&!item.scene_shot;
function contiguous(video,position=video?.currentTime){
  const ranges=video?.buffered;
  for(let i=0;i<ranges?.length;i++){
    if(ranges.start(i)>position+.02)break;
    if(ranges.end(i)>position)return ranges.end(i)-position;
  }
  return 0;
}
// Keep the last presented image on the scene canvas until a successor decodes.
export class CharacterPlayer {
  static build='20270101-live5';
  static get endpoint(){
    // Record which URL the browser used, without logging an address.
    // The port alone cannot establish a physical network path.
    const {hostname,port}=globalThis.location||{};
    if(['localhost','127.0.0.1','[::1]'].includes(hostname))return 'loopback';
    return port==='8870'||port==='8444'?port:'other';
  }
  constructor(canvas,onEvent){
    this.canvas=canvas;this.ctx=canvas.getContext('2d',{alpha:false});this.emit=onEvent;
    this.scene=document.createElement('canvas');this.scene.width=canvas.width;this.scene.height=canvas.height;
    this.sc=this.scene.getContext('2d',{alpha:false});
    this.outgoing=document.createElement('canvas');
    this.outgoing.width=this.scene.width;this.outgoing.height=this.scene.height;
    this.outCtx=this.outgoing.getContext('2d',{alpha:false});
    this.sample=document.createElement('canvas');this.sample.width=96;this.sample.height=64;
    this.sctx=this.sample.getContext('2d',{willReadFrequently:true});
    this.pool=new Map();this.assets={};this.characters=[];
    this.selections=new WeakMap();
    this.progressive=true;
    this.playedFiles=new WeakSet();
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
      // Request both permissions in this gesture. Some mobile browsers
      // only grant one. On those, keep the single-element byte queue.
      if(!this.directSpare&&!this.directVideo?.h3Entry&&this.performanceMode!=='game'){
        const spare=this.directSpare=this.makeVideo();
        spare.src='/static/media-unlock.mp4';
        spare.play()?.then(()=>{
          if(spare===this.directSpare&&!spare.h3Entry){
            spare.pause();
            this.spareReady=true;
          }
        }).catch(()=>{});
      }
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
  playbackEvidence(entry){
    const v=entry.video, stream=entry.stream;
    const data={hidden:document.hidden,next_sequence:this.queue[0]?.sequence,
      scheduled:stream?.scheduled,appended:stream?.completed,playable:stream?.playable};
    try{
      const ranges=v.buffered, t=v.currentTime;
      data.ahead_ms=0;
      for(let i=0;i<ranges.length;i++){
        if(ranges.start(i)>t){
          data.next_range_ms=Math.round((ranges.start(i)-t)*1000);
          break;
        }
        if(ranges.end(i)>=t)data.ahead_ms=Math.round((ranges.end(i)-t)*1000);
      }
      data.dropped_frames=v.getVideoPlaybackQuality?.().droppedVideoFrames;
    }catch{} // Detached elements can lose their ranges during cancellation.
    return data;
  }
  makeVideo(){
    const video=document.createElement('video');video.preload='auto';video.playsInline=true;
    video.setAttribute('playsinline','');video.setAttribute('webkit-playsinline','');
    video.dataset.mediaId=String(++this.videoSerial);
    video.style.cssText='position:fixed;width:2px;height:2px;opacity:0.01;pointer-events:none;bottom:0;left:0';document.body.append(video);
    for(const ev of ['loadedmetadata','loadeddata','canplay','playing','timeupdate','waiting','stalled','suspend','abort','ended','error']){
      video.addEventListener(ev,()=>{const e=video.h3Entry;if(!e)return;
        if(ev==='error'){
          if(e.feed){e.feed.fail('media error');return}
          e.mediaError=true;
          if(e.item.event==='generating'&&e!==this.loadingEntry){this.dispose(e);return}
          if(e.stream){e.stream.fail('media error');return}
          if(e.item.rendition&&this.current?.entry===e)this.recoverRendition(this.current);
        }
        if(ev==='waiting'&&e.stream){
          if(!e.stall||Math.abs(video.currentTime-e.stall.time)>.02)e.stall={time:video.currentTime};
          e.stall.waiting=true;
        }
        if(ev==='waiting'&&this.current?.entry===e&&this.liveDLSS?.scaled){
          // Yield bandwidth immediately if the original media needs to buffer.
          this.liveDLSS.fail('slow');
        }
        // After a fallback the final native clip can dispatch ended
        // before its ended getter agrees. Advance only at its actual
        // endpoint, never on a stalled MSE clock or a reused element.
        if(ev==='ended'&&this.current?.entry===e&&(video.ended||
           (!e.stream&&e.item.final_segment&&video.duration>0&&
            Math.abs(video.duration-video.currentTime)<.02)))this.current.ended=true;
        this.emit('media',{name:ev,element_id:video.dataset.mediaId,sequence:e.item.sequence,revision:e.item.revision,
          ...((ev==='waiting'||ev==='playing')&&e.item.sequence?this.playbackEvidence(e):{}),
          url:String(e.item.url).split('/').slice(-2).join('/'),rs:video.readyState,network_state:video.networkState,
          paused:video.paused,muted:video.muted,t:+video.currentTime.toFixed(3),error_code:video.error?.code||null,
          route:e.node?'webaudio':'direct',audio_decoded_bytes:video.webkitAudioDecodedByteCount??null});
      });
    }
    if(video.requestVideoFrameCallback){
      const onFrame=(_,metadata)=>{
        if(video.h3Entry){
          video.h3Entry.decodedAt=performance.now();
          video.h3Entry.displayTime=metadata?.mediaTime;
        }
        video.requestVideoFrameCallback(onFrame);
      };
      video.requestVideoFrameCallback(onFrame);
    }
    return video;
  }
  // Safari grants audio to one element. Download *bytes* without touching
  // that element or its clock until the previous clip has actually ended.
  prepareSegment(item){
    if(this.stopped||this.disconnected||this.recordBoundary||item.revision!==this.revision)return;
    if(item.sequence<=this.lastSequence||this.queue.some(q=>q.sequence===item.sequence))return;
    // The game URL is final even during generation. Establish the request
    // while the GPU works. The endpoint waits for publication and the queue
    // still requires the approved event before it can start this decoder.
    if(this.progressive&&this.performanceMode==='game'&&item.game_target&&
       item.event==='generating'&&item.audio==='none'){
      return this.preload(item).catch(e=>{if(e.name!=='AbortError')throw e});
    }
    if(this.progressive&&item.raw_head&&item.event==='generating'&&this.performanceMode==='dialogue'){
      // The final sentence may still own the spare decoder. Wait for it
      // to start before opening the next head's publication-gated GET.
      this.pendingHead=item;
      this.warmHead();
      return;
    }
    if(item.game_target||this.progressive)return;
    if(item.role==='head'&&this.canvas?.style?.visibility==='hidden'&&!this.openingWait){
      const wait=this.openingWait=document.createElement('progress');
      wait.id='openingWait';
      wait.setAttribute('aria-labelledby','phase');
      this.canvas.after(wait);
    }
    // Selection belongs to the published item. Never race it with an early
    // Range request or append a different resolution to a shared MSE stream.
    if(item.single_stream||this.liveDLSS?.singleStream){
      if(item.event!=='generating')this.prefetchNative(item);
      return;
    }
    if(item.role==='head'&&item.continuous_audio&&!this.speechStream&&!this.streamStalled&&SpeechStream.supported()){
      try{this.speechStream=new SpeechStream(reason=>this.recoverStream(reason),this.emit,(next,reason)=>{
        this.emit('stream_fallback',{sequence:next.sequence,reason});
        this.prefetchNative(next);
      })}
      catch(error){this.emit('stream_fallback',{reason:error.message})}
    }
    if(item.role==='head')this.emit('speech_route',{sequence:item.sequence,revision:item.revision,endpoint:CharacterPlayer.endpoint,
      route:this.speechStream&&!this.speechStream.sealed?(window.ManagedMediaSource?'keyframes':'stream'):'native',
      managed:!!window.ManagedMediaSource,previousStall:!!(this.streamStalled||this.managedRetried)});
    if(this.speechStream&&!this.speechStream.sealed){this.speechStream.request(item);return}
    if(!this.directAudio)return this.preload(item);
    if(item.role==='head'&&!(item.segment_count>1)){
      if(this.state!=='speech'&&!this.current?.item.audible&&!this.buffering)return this.preload(item);
      return;
    }
    this.downloadSpeech(item);
  }
  async prefetchNative(item){
    try{
      await this.selectPlayback(item);
      if(this.stopped||this.disconnected||!this.ownsPlayout(item))return;
    }catch{return}
    if(this.directAudio&&(!this.progressive||item.audio!=='none'))this.downloadSpeech(item);
    else this.preload(item).catch(()=>{});
  }
  checkNativeSuccessor(current){
    // A snapshot can approve several clips before the first fragment
    // fails. No new event will request those clips as ordinary MP4s.
    const next=current.nativeNext, video=current.entry.video;
    if(!current.held&&!current.breath&&!this.disconnected&&!this.switching&&
       next===this.queue[0]&&next.revision===this.revision&&video.currentTime<current.item.duration/2){
      // Do not compete with the visible clip on a slow connection. If
      // buffering takes over half its window, keep native Range playback.
      const ranges=video.buffered;
      if(!current.entry.blobUrl&&(ranges.length!==1||ranges.start(0)>video.currentTime+.08||
         ranges.end(0)<current.item.duration-.08))return;
      this.prefetchNative(next);
    }
    current.nativeNext=null;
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
    if(item.rendition&&this.liveDLSS?.nrOff)return null;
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
        const expected=item.rendition&&Number(response.headers.get('content-length'));
        if(expected&&expected!==blob.size)return null;
        this.emit('speech_download',{sequence:item.sequence,bytes:blob.size,
          headers_ms:Math.round(headers-started),body_ms:Math.round(performance.now()-headers)});
        return blob;
      }catch(error){
        if(signal.aborted)return null;
        if(!item.rendition&&!attempt&&headers&&req.signal.aborted){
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
  cancelSpeechDownloads(keepStream=false,keepItem=null){
    // Release retired approval gates as well as open requests. Otherwise
    // the next revision can wait forever behind an unapproved predecessor.
    for(const entry of this.pool?.values()||[]){
      if(entry.feed&&entry!==this.current?.entry&&entry.item!==keepItem)this.dispose(entry);
    }
    if(this.speechStream&&!keepStream){
      this.speechStream.cancel();this.speechStream=null;
      if(this.current?.entry.stream&&!this.current.held)this.hold({cancelled:true});
    }
    if(!this.speechDownloads)return;
    for(const [url,ticket] of this.speechDownloads){
      if(keepItem&&ticket.item===keepItem)continue;
      ticket.controller.abort();ticket.resolve?.(null);
      this.speechDownloads.delete(url);
    }
  }
  checkStreamProgress(now){
    const current=this.current, entry=current?.entry;
    if(!entry?.stream||entry.stream!==this.speechStream||current.held||this.switching||
       current.state!=='speech'||this.stopped||this.disconnected)return;
    const {video,item}=entry;
    // Some decoders stop advancing with a full buffer and no waiting
    // event. Reuse a single sample record on the normal hot path.
    const stall=entry.stall??={time:video.currentTime};
    if(video.ended||current.ended||Math.abs(video.currentTime-stall.time)>.02){
      if(stall.repairAt!=null)this.emit('stream_repair',{sequence:item.sequence,
        stage:'progress',elapsed_ms:Math.round(now-stall.repairAt),t:video.currentTime});
      stall.time=video.currentTime;
      stall.since=stall.repairAt=null;
      stall.waiting=false;
      return;
    }
    // At a boundary, the video clock can stop just short of the next clip.
    // Wait for that clip to finish appending. A final tail has no successor.
    const atEnd=this.mediaTime(current)>=item.duration-.1;
    const affected=atEnd&&!item.final_segment?this.queue[0]:item;
    if(video.paused||video.seeking||document.hidden||(entry.node&&this.audio?.state!=='running')||
       !this.ownsPlayout(item)||
       !affected||!this.ownsPlayout(affected)||!(entry.stream.completed>=affected.sequence)){
      stall.since=null;
      return;
    }
    if(now-stall.last>500)stall.since=null;
    stall.last=now;
    stall.since??=now;
    if(now-stall.since<(stall.waiting?150:1500))return;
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
    }else if(!hole&&now-stall.since<1500)return;
    // A single managed-buffer hole should not force native element resets
    // for every subsequent answer. Retry on one new head only. If it fails
    // again, or the stall has no gap, keep the conservative native route.
    if(hole&&window.ManagedMediaSource&&!this.managedRetried)this.managedRetried=true;
    else this.streamStalled=true;
    this.recoverStream('playback stalled after append',{
      source:entry.stream.source.constructor.name,completed:entry.stream.completed,
      t:video.currentTime,rs:video.readyState,buffered,hole,affected:affected.sequence,
      trigger:stall.waiting?'waiting':'clock',stall_ms:Math.round(now-stall.since)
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
        // Keep the complete timeline of each approved successor, including
        // its original quiet lead, when changing playback routes.
        next.startAt??=0;
        const bytes=stream.recent.get(next.sequence);
        if(bytes)this.cacheSpeech(next,bytes);
        else this.prefetchNative(next);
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
    if(!this.stopped&&!this.disconnected&&this.ownsPlayout(item))this.play(item,'speech',false,backup);
  }
  cacheSpeech(item,blob){
    this.speechDownloads.set(item.url,{controller:new AbortController(),blob,ready:Promise.resolve(blob)});
  }
  mediaTime(current){
    return current.entry.video.currentTime-(current.entry.stream?current.item.streamOffset:0);
  }
  useOriginal(item,disabled=false){
    if(!disabled&&!this.gameOutput(item)&&this.liveDLSS?.required?.(item)){
      this.emit('serial_nr_wait',{sequence:item.sequence,reason:'Experimental serial NR failed; playback paused'});
      throw new Error('Experimental serial NR paused; retry playback or disable NR');
    }
    if(!disabled)this.emit('stream_fallback',{sequence:item.sequence,reason:'rendition unavailable'});
    // Speech can recover through the ordinary endpoint even after grant
    // eviction. Idle cache paths remain entirely server-resolved.
    const prefix=item.url.split('/renditions/')[0];
    item.url=item.original_url||(item.sequence&&prefix!==item.url?
      prefix+'/segments/'+item.sequence+'.mp4?revision='+item.revision:item.url+'?raw=1');
    delete item.rendition;
    delete item.bytes;
    delete item.single_job;
    item.single_status=disabled?'off':'fallback';
  }
  checkRendition(item){
    // A snapshot, queued speech or preloaded idle may predate the switch.
    // Re-select before starting the next file, leaving the playing clock alone.
    if(!item.rendition||(!this.gameOutput(item)&&!this.liveDLSS?.preferRaw?.(item)))return false;
    if(!this.gameOutput(item)&&this.liveDLSS.required?.(item))return false;
    const entry=this.pool.get(item.url);
    if(entry&&entry!==this.current?.entry)this.dispose(entry);
    this.speechDownloads.get(item.url)?.controller.abort();
    this.speechDownloads.delete(item.url);
    this.useOriginal(item,true);
    return true;
  }
  selectPlayback(item,again=false){
    if(this.gameOutput(item)){
      this.checkRendition(item);
      item.single_required=false;item.single_status='off';item.enhancement_disabled='game';
      return;
    }
    if(!this.liveDLSS?.resolve)return;
    if(this.selections.has(item))return this.selections.get(item);
    this.checkRendition(item);
    // Leave a prefetched file in place unless its options are obsolete.
    if(!again&&this.pool.has(item.url)&&item.single_status!=='off'&&!this.liveDLSS.preferRaw(item)&&
       (!this.liveDLSS.required?.(item)||item.rendition))return;
    const selection=this.liveDLSS.resolve(item,again);
    if(!selection)return;
    const accept=file=>{
      if(!file)return;
      const previous=this.pool.get(item.url);
      if(previous&&previous.item===item&&previous===this.current?.entry)return;
      if(file.url!==item.url){
        if(previous&&previous!==this.current?.entry)this.dispose(previous);
        this.speechDownloads.get(item.url)?.controller.abort();
        this.speechDownloads.delete(item.url);
      }
      this.liveDLSS.apply(item,file);
    };
    if(!selection.then)return accept(selection);
    const pending=selection.then(accept).finally(()=>this.selections.delete(item));
    this.selections.set(item,pending);
    return pending;
  }
  gameOutput(item){
    return this.performanceMode==='game'||(!this.performanceMode&&item?.enhancement_disabled==='game');
  }
  recoverRendition(current){
    const {item,entry,state}=current;
    if(!this.gameOutput(item)&&this.liveDLSS?.required?.(item)){
      entry.video.pause();
      current.held=true;current.heldAt=performance.now();
      current.enhancementPaused=true;
      this.emit('player_error',{message:'Experimental serial NR paused; retry playback or disable NR',
        sequence:item.sequence,revision:item.revision});
      return;
    }
    if(current.held||this.switching||this.stopped||this.disconnected||
       (state==='speech'&&!this.ownsPlayout(item)))return;
    item.startAt=Math.max(0,Math.min(this.mediaTime(current),item.duration-.04));
    entry.video.pause();
    current.held=true;current.heldAt=performance.now();
    this.dispose(entry);
    this.useOriginal(item);
    if(state==='speech')this.queue.unshift(item);
    this.play(item,state,true);
  }
  canStream(item){
    return this.progressive&&!item.kind&&!item.rendition&&!item.nativeFallback&&!item.rangeFallback&&(!item.cutscene||item.game_target)&&
      (this.performanceMode==='game'||this.performanceMode==='dialogue')&&
      /\/segments\/\d+\.mp4\?revision=/.test(item.url)&&
      SpeechStream.liveSupported(item.audio==='none');
  }
  openLive(entry){
    const {video,item}=entry;
    // Separate source buffers keep revision fences and track changes local.
    // The next decoder may open early, but its GET cannot compete with the
    // body or a Range recovery of the clip at the front of the queue.
    const prior=this.deliveryTail;
    const fail=reason=>{
      if(entry.disposed||!entry.feed)return;
      this.emit('stream_fallback',{sequence:item.sequence,reason});
      const position=video.currentTime, resume=!video.paused;
      const cached=entry.feed.recent.get(item.sequence);
      entry.feed.cancel();entry.feed=null;
      URL.revokeObjectURL(entry.blobUrl);
      entry.blobUrl=cached?URL.createObjectURL(cached):null;
      video.src=entry.blobUrl||item.url;video.load();
      if(position>0)video.currentTime=position;
      if(resume)video.play()?.catch(()=>{});
    };
    const feed=entry.feed=new SpeechStream(fail,(name,d)=>{
      if(name==='speech_download'&&d.body_ms>0&&d.bytes>0){
        const rate=Math.min(100000,Math.max(1,Math.round(8*d.bytes/d.body_ms)));
        // Step down promptly, recover gradually after a radio dip.
        this.updateDelivery(rate,true);
      }
      this.emit(name,d);
    },(_,reason)=>fail(reason));
    feed.live=true;feed.silent=item.audio==='none';
    feed.linkRate=()=>this.deliveryKbps;
    feed.runway=()=>{
      const current=this.current;
      const prior=current&&current.entry!==entry&&current.state==='speech'&&!current.held?
        contiguous(current.entry.video):0;
      return prior+contiguous(video);
    };
    // A full window can take longer than its duration after a radio drop.
    // Signal a sustained decrease before the next encode starts. Upgrades
    // still require a complete body, so a fast prefix cannot raise the cap.
    feed.sampleRate=rate=>{
      if(!this.deliveryKbps||rate<this.deliveryKbps*.85)this.updateDelivery(rate);
    };
    this.deliveryTail=new Promise(resolve=>{feed.releaseLive=resolve});
    entry.blobUrl=feed.attach(video);
    const start=Promise.resolve(prior).then(()=>{
      if(!feed.cancelled)feed.request({...item,role:'head',segment_count:1});
    });
    entry.approve=approved=>{
      entry.approve=null;
      start.then(()=>{
        if(!feed.cancelled)feed.enqueue({...approved,role:'head',segment_count:1,final_segment:true});
      }).catch(e=>feed.fail(e.message));
    };
    if(item.event!=='generating')entry.approve(item);
  }
  updateDelivery(rate,complete=false){
    // Remember a recent slow window through a short speed recovery. Two
    // already encoded files can outlive an optimistic bandwidth sample.
    if(complete){
      const recent=this.deliveryHistory??=[];
      recent.push(rate);
      if(recent.length>4)recent.shift();
      rate=Math.min(rate,Math.round(Math.min(...recent)*1.1));
    }
    this.deliveryKbps=!this.deliveryKbps||rate<this.deliveryKbps?rate:
      Math.round(.7*this.deliveryKbps+.3*rate);
  }
  checkLiveProgress(now){
    const current=this.current,entry=current?.entry;
    if(!entry?.feed||entry.feed.completed!==entry.item.sequence)return;
    const video=entry.video;
    if(current.held||current.ended||video.paused||video.ended||video.seeking||
       this.switching||this.disconnected||document.hidden||
       Math.abs(video.currentTime-(entry.lastPosition??-1))>.02){
      entry.lastPosition=video.currentTime;
      entry.lastProgress=now;
    }else if(now-entry.lastProgress>1600){
      entry.feed.fail('decoder stalled after append');
    }
  }
  async preload(item,download=null,selected=false){
    if(!selected){
      const lookup=this.selectPlayback(item);
      if(lookup)await lookup;
    }
    if(item.game_target&&(this.stopped||this.disconnected||!this.ownsPlayout(item)||
       (!item.playback_epoch&&this.latestGame?.revision===item.revision&&this.latestGame.sequence>item.sequence&&this.buffering?.item!==item))){
      throw new DOMException('Game target superseded','AbortError');
    }
    if(this.checkRendition(item))download=null;
    if(this.pool.has(item.url))return this.pool.get(item.url).ready;
    // Assign an audible source only once, on the gesture-authorized element.
    // Silent clips keep their own preloaded decoder through the handoff.
    const warm=!selected&&this.spareReady&&this.directAudio&&!item.kind&&item.audio!=='none';
    const persistent=!!warm||(this.directAudio&&!item.kind&&item.audio!=='none'&&selected);
    const video=warm?this.directSpare:persistent?(this.directVideo||(this.directVideo=this.makeVideo())):this.makeVideo();
    if(persistent&&video.h3Entry){
      const previous=video.h3Entry;
      this.pool.delete(previous.item.url);
      if(previous!==this.current?.entry)this.dispose(previous);
    }
    const entry={video,item,persistent,warm:!!warm,node:null,decodedAt:0};this.pool.set(item.url,entry);video.h3Entry=entry;
    // Readiness here means source assigned, NOT loadeddata. play() must be
    // invoked even if iOS never emits loadeddata during preload.
    entry.ready=(async()=>{
      if(item.kind&&item.rendition){
        entry.download=new AbortController();
        const blob=await this.fetchSpeech({item,controller:entry.download});
        if(entry.disposed||this.pool.get(item.url)!==entry)throw new DOMException('Idle discarded','AbortError');
        if(this.checkRendition(item))return this.preload(item);
        if(!blob){
          this.dispose(entry);
          this.useOriginal(item);
          return this.preload(item);
        }
        entry.download=null;
        entry.blobUrl=URL.createObjectURL(blob);video.src=entry.blobUrl;
        video.loop=false;
      }else if(item.continuous && item.kind==='h3idle' && item.audible===false){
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
        else if(this.canStream(item)){
          try{this.openLive(entry)}
          catch(error){
            entry.feed?.cancel();entry.feed=null;
            this.emit('stream_fallback',{sequence:item.sequence,reason:error.message});
          }
        }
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
    entry.feed?.cancel();
    if(entry.loopFile)this.discardIdle(entry.loopFile);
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
  retireVisualHistory(){
    // Keep the live decoder and fallback canvas until the replacement plays.
    this.clearStandby(this.current?.entry);
    this.previousPixels=this.boundaryPending=this.worldFrames=this.interrupted=null;
    if(this.current){
      delete this.current.motion;
      delete this.current.returning;
    }
    for(const entry of [...this.pool.values()]){
      if(entry!==this.current?.entry && (entry.item.id||entry.item.sequence))this.dispose(entry);
    }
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
    if(this.directorMode)return;
    const entries=Object.values(this.assets).filter(a=>a.character===cid&&['breathe','listen'].includes(a.kind));
    const results=await Promise.allSettled(entries.map(a=>this.preload(a)));
    for(const r of results)if(r.status==='rejected')this.emit('asset_error',{message:r.reason.message});
    if(!results.some(r=>r.status==='fulfilled'))throw Error('待机画面暂时无法加载，请重试。');
  }
  replacePortrait(cid,preview,version){
    this.clearRole();
    return this.setCharacter(cid,preview,version);
  }
  clearRole({keepFrame=true}={}){
    this.clearOpeningWait();
    this.liveDLSS?.reset();
    this.portraitTone?.reset();
    this.previewTicket=this.worldFrames=this.returning=null;
    this.listen=this.worldWaiting=false;
    this.refreshTicket?.controller.abort();
    this.refreshTicket=null;
    // Replacing the shared slot keeps its character ID. End all old work,
    // including any in-flight preview decode, before drawing the new face.
    const current=this.current?.entry;
    this.interrupted=this.failedItem=null;
    this.cancelPending();this.playGeneration++;
    this.cancelSpeechDownloads();
    this.queue=[];this.discardIdle();this.clearStandby();
    this.releaseCurrent();
    if(current)this.dispose(current);
    for(const entry of [...this.pool.values()]){
      if(entry.item.sequence||entry.item.id)this.dispose(entry);
    }
    this.lastEndpoint=this.boundaryPending=this.previousPixels=null;
    this.hasFrame=this.startedReply=this.drained=false;
    this.outCtx.clearRect(0,0,this.outgoing.width,this.outgoing.height);
    this.sc.clearRect(0,0,this.scene.width,this.scene.height);
    // The display can keep its last pixels without keeping a playable item,
    // a fade source or an idle parent. Never carry pixels between libraries.
    if(!keepFrame){
      this.ctx.clearRect(0,0,this.canvas.width,this.canvas.height);
      this.canvas.style.visibility='hidden';
    }
    this.directVideo?.pause();
    this.directSpare?.pause();
    if(this.directSpare?.h3Entry?.disposed){
      this.directSpare.h3Entry=null;
      this.directSpare.removeAttribute('src');
      this.directSpare.load();
    }
    if(this.directVideo?.h3Entry?.disposed){
      this.directVideo.h3Entry=null;
      this.directVideo.removeAttribute('src');
      this.directVideo.load();
    }
  }
  clearOpeningWait(){
    this.openingWait?.remove();
    this.openingWait=null;
  }
  async setCharacter(cid,preview=null,version=0,world=false,scene=false,{deferPreview=false,dialogueIdle:ordinary=false}={}){
    const ticket=this.previewTicket={};
    const changed=this.character!==cid;this.character=cid;
    if(changed){this.interrupted=null;this.cancelSpeechDownloads();this.lastEndpoint=null;this.discardIdle();this.queue=[];this.drained=false;this.startedReply=false;this.cancelPending();this.releaseCurrent()}
    if(world&&this.current&&this.current.item.shot_version!==version){
      this.discardIdle();this.lastEndpoint=null;this.releaseCurrent();
    }
    const ready=this.prepareCharacterMedia(ticket,cid,preview,version,world,scene,ordinary);
    if(deferPreview&&preview)ready.catch(e=>this.emit('asset_error',{message:e.message}));
    else await ready;
  }
  async prepareCharacterMedia(ticket,cid,preview,version,world,scene,ordinary){
    if(preview&&!this.current){
      const image=new Image();
      image.src=preview;
      try{
        await image.decode();
        if(this.previewTicket!==ticket||this.stopped||cid!==this.character||this.current||
           (this.switching&&!this.buffering))return;
        this.resizeScene(image.naturalWidth,image.naturalHeight);
        this.sc.drawImage(image,0,0);
        this.canvas.style.visibility='visible';
        this.hasFrame=true;
        // A slow portrait may arrive during play(). Show it without taking
        // ownership of the pending video or starting another idle chain.
        if(this.buffering)return;
        const item={kind:'tail-breathe',character:cid,url:preview,shot_version:version,world_shot:world,scene_shot:scene,dialogue_idle:ordinary};
        const entry={item,video:this.makeVideo()};
        this.current={item,entry,state:'idle',started:performance.now()};
        this.captureBreath(this.current);
      }catch(error){
        if(this.previewTicket!==ticket||this.stopped||cid!==this.character)return;
        this.emit('asset_error',{message:error.message});
      }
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
    // A fresh recording can be reattached before the first commit. Guests
    // have no stock loop and must be able to wait for their own first frame.
    if(!Object.values(this.assets).some(a=>a.character===cid&&['breathe','listen'].includes(a.kind)))return;
    await this.warmCharacter(cid);
    if(ticket===this.previewTicket&&cid===this.character&&!this.current)this.playIdle().catch(e=>this.emit('player_error',{message:e.message}));
  }
  cancelPending(){
    if(!this.buffering&&!this.switching)return;
    this.playGeneration++;this.loadingEntry?.cancelWait?.();this.loadingEntry?.video.pause();
    this.loadingEntry=null;this.startingIdle=null;this.buffering=null;this.switching=false;this.failedItem=null;
    this.state=this.current?.held?'idle':this.current?.state||'idle';this.emit('speech_gate',{blocked:false});
  }
  async finishForRecording(){
    // Finish the visible window only. A single MSE element may already
    // contain the next window, so use the local clip clock, not video.ended.
    const current=this.current;
    this.recordBoundary=true;
    this.cancelPending();
    this.interruptIdle();
    this.queue=[];
    this.interrupted=null;
    if(current?.entry.stream===this.speechStream)this.speechStream=null;
    this.cancelSpeechDownloads();
    for(const entry of [...this.pool.values()]){
      if(entry!==current?.entry&&(entry.item.sequence||entry.item.id))this.dispose(entry);
    }
    if(current&&!current.held&&!current.breath&&!current.entry.video.loop){
      const end=current.item.duration;
      const limit=performance.now()+1000*(end||6)+2000;
      while(current===this.current&&!current.held&&!current.entry.video.ended&&
            !current.entry.video.error&&this.mediaTime(current)<end-.01&&performance.now()<limit){
        await new Promise(resolve=>setTimeout(resolve,16));
      }
    }
    if(current&&current===this.current){
      this.hold();
      this.releaseCurrent();
      this.dispose(current.entry);
    }
    this.clearStandby();
    this.lastEndpoint=null;
    this.boundaryPending=null;
    this.previousPixels=null;
    this.hasFrame=false;
    this.outCtx.clearRect(0,0,this.outgoing.width,this.outgoing.height);
    this.sc.clearRect(0,0,this.scene.width,this.scene.height);
    this.recordBoundary=false;
  }
  ownsPlayout(item){
    return (item.carryRevision??item.revision)===this.revision;
  }
  discardUnpublished(){
    this.pendingHead=null;
    for(const entry of this.pool?.values()||[]){
      if(entry.item.event==='generating'&&entry!==this.current?.entry)this.dispose(entry);
    }
  }
  dialogueTail(){
    const c=this.current;
    if(this.performanceMode!=='dialogue'||!this.progressive||c?.state!=='speech'||c.held||
       c.item.revision!==this.revision||this.queue.length>1)return null;
    const last=this.queue[0]||c.item;
    if(!last.final_segment||last.revision!==this.revision||last.cutscene)return null;
    // Only an already approved raw window can cross the revision boundary.
    // A pending enhancement must still belong to its original selection.
    if(last!==c.item&&(!last.playback_epoch||last.rendition||last.single_required))return null;
    return last;
  }
  beginRevision(revision,{reset=false,carry=false,gameTail=0}={}){
    // SSE and the HTTP/voice acknowledgement may arrive in either order.
    // Re-observing the same revision must not cancel its queued or loading video.
    if(!reset&&revision===this.revision)return;
    this.discardUnpublished();
    this.clearOpeningWait();
    this.portraitTone?.reset();
    const bridge=!reset&&gameTail&&revision===this.revision+1;
    const saved=this.interrupted, paused=saved?.items[0];
    // Transport loss can race the first acknowledgement of this command.
    // Keep only the one approved final item at its actual paused position.
    if(bridge&&this.disconnected&&saved?.revision===this.revision&&saved.items.length===1&&
       paused.revision===this.revision&&paused.sequence===gameTail&&paused.final_segment){
      saved.revision=paused.carryRevision=revision;
    }else this.interrupted=null;
    // A game command may render while an acknowledged, fully appended
    // final clip is playing. Preserve its original media revision for the
    // end event and recovery GET. New media belongs to a separate clock.
    const current=this.current, stream=this.speechStream;
    const finish=!!(bridge&&current?.state==='speech'&&
      !current.held&&current.item.final_segment&&current.item.sequence===gameTail&&
      current.item.revision===this.revision&&stream&&stream===current.entry.stream&&
      stream.completed===gameTail&&!stream.cancelled&&!this.queue.length);
    if(finish){
      stream.sealed=gameTail;
      current.item.carryRevision=revision;
    }
    const tail=this.nextDialogueTail;
    this.nextDialogueTail=null;
    const keep=!!(tail&&!reset&&revision===this.revision+1&&this.queue[0]===tail&&tail.revision===this.revision);
    if(keep)tail.carryRevision=revision;
    this.cancelSpeechDownloads(finish,keep?tail:null);
    this.emit('player_revision',{previous:this.revision,next:revision,reset,
      ...(finish?{game_tail:gameTail}:{}),...(keep?{dialogue_tail:tail.sequence}:{})});
    if(!(keep&&this.buffering?.item===tail)&&(this.buffering||this.current)&&(!carry||!this.startingIdle?.continuous))this.cancelPending();
    if(!carry)this.discardIdle();
    this.revision=revision;this.lastSequence=0;this.queue=keep?[tail]:[];this.drained=false;this.startedReply=false;this.thinking=true;
  }
  releaseCurrent(){
    const entry=this.current?.entry;
    entry?.video.pause();
    if(entry?.feed)this.dispose(entry);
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
         this.ownsPlayout(current.item)){
        current.entry.video.pause();
        current.held=true;current.heldAt=performance.now();this.state='idle';
        const startAt=Math.max(0,this.mediaTime(current));
        items.unshift({...current.item,startAt});
        this.emit('speech_gate',{blocked:false});
      }
      const cached=new Map();
      for(const item of items.slice(0,4)){
        const blob=this.pool?.get(item.url)?.feed?.recent.get(item.sequence)||
          this.speechStream?.recent.get(item.sequence)||this.speechDownloads.get(item.url)?.blob;
        if(blob&&blob.size<=1048576)cached.set(item.url,blob);
      }
      this.interrupted=items.length?{revision:this.revision,items,cached}:null;
      if(items.length)this.emit('speech_interrupted',{revision:this.revision,sequence:items[0].sequence,
        position:items[0].startAt||0,count:items.length});
      this.cancelSpeechDownloads();this.cancelPending();this.queue=[];this.thinking=true;this.hold();
      if(pending?.stream)this.dispose(pending);
      if(current?.entry.stream||current?.entry.feed)this.dispose(current.entry);
      return;
    }
    // The connection owner checked the session snapshot before service-up.
    // A changed session/revision, explicit stop or hangup clears the snapshot.
    const saved=this.interrupted;this.interrupted=null;
    if(!saved||this.stopped||saved.revision!==this.revision)return;
    this.queue=saved.items;
    for(const item of this.queue){
      if(this.liveDLSS?.singleStream)this.playedFiles.add(item);
      const blob=saved.cached.get(item.url);
      if(blob)this.cacheSpeech(item,blob);
    }
    const [first,...rest]=this.queue;
    this.emit('speech_resumed',{revision:this.revision,sequence:first.sequence,
      position:first.startAt||0,count:this.queue.length});
    this.play(first,'speech');
    if(this.directAudio)for(const item of rest)if(!this.canStream(item))this.downloadSpeech(item);
  }
  setListening(value){
    this.listen=value;
    if(!this.switching&&(this.current?.held||this.current?.state==='idle')){
      this.state=value?'listening':this.thinking?'thinking':'idle';
      if(value&&this.current.item.kind!=='listen'&&!this.current.item.continuous)this.playIdle();
    }
  }
  hold({cancelled=false}={}){
    const current=this.current;
    if(!current||current.held)return;
    current.entry.video.pause();
    current.held=true;current.heldAt=performance.now();
    this.state=this.listen?'listening':this.thinking?'thinking':'idle';
    this.emit('speech_gate',{blocked:false});
    if(current.state==='speech'){
      if(cancelled)this.emit('speech_cancelled',{sequence:current.item.sequence,revision:current.item.revision,
        media_time:this.mediaTime(current),duration:current.item.duration});
      else this.endSpeech(current);
    }
  }
  endSpeech(current){
    this.emit('speech_end',{sequence:current.item.sequence,revision:current.item.revision,
      final_segment:current.item.final_segment,media_time:this.mediaTime(current),
      last_sound_ms:current.lastSoundAt});
  }
  canReplay(current){
    if(this.directorMode)return false;
    const entry=current.entry;
    const refreshing=this.refreshTicket && !this.refreshTicket.controller.signal.aborted &&
      this.refreshTicket.parent===entry.item.id;
    return (refreshing||dialogueIdle(entry.item)||this.listen||this.thinking||this.worldWaiting)&&silentIdle(entry.item)&&
      entry.item.id===this.lastEndpoint&&entry.item.character===this.character&&
      !entry.mediaError&&!entry.replayFailed;
  }
  primeLoop(again=false){
    // A different representation gets its own decoder. Never replace src on
    // the visible beat, or acknowledge a replay as another generated child.
    const entry=this.current?.entry;
    if(!this.liveDLSS?.singleStream||!entry||entry.disposed||!this.canReplay(this.current))return;
    const candidate={...(entry.loopSelection||entry.item)};
    const prior=entry.loopFile;
    if(prior?.rendition&&this.liveDLSS.preferRaw(prior)){
      this.discardIdle(prior);
      entry.loopFile=null;
    }
    const request=entry.loopRequest={};
    const prepare=file=>{
      if(entry.disposed||entry.loopRequest!==request||this.current?.entry!==entry)return;
      entry.loopRequest=null;
      this.liveDLSS.apply(candidate,file);
      this.checkRendition(candidate);
      entry.loopSelection=candidate;
      if(candidate.url===entry.item.url){
        if(entry.loopFile)this.discardIdle(entry.loopFile);
        entry.loopFile=null;
        return;
      }
      if(entry.loopFile?.url===candidate.url)return;
      if(entry.loopFile)this.discardIdle(entry.loopFile);
      entry.loopFile=candidate;
      this.preload(candidate,null,true).catch(()=>{
        if(entry.loopFile===candidate){
          entry.loopFile=null;
          if(this.liveDLSS.preferRaw(entry.item))entry.replayFailed=true;
        }
      });
    };
    const selection=this.liveDLSS.resolve(candidate,again);
    if(selection?.then)selection.then(prepare).catch(()=>{});
    else prepare(selection);
  }
  async playIdle(){
    if(this.directorMode)return;
    if(this.stopped||this.recordBoundary||this.rolePending)return;
    if(this.disconnected||this.switching||this.queue.length)return;
    const current=this.current;
    if(current?.state==='speech'&&!current.held)return;
    // A voice acknowledgement can arrive with a decoded successor in hand.
    // Leave the current silent clip on the clock until natural end or speech.
    const keepPlaying=current?.item.continuous||(dialogueIdle(current?.item)&&silentIdle(current.item));
    if(keepPlaying&&!current.held&&!current.breath&&!current.replay)return;
    const waiting=this.listen||this.thinking||this.worldWaiting;
    let item=current?.item.afterIdle;
    if(!item||(waiting&&!silentIdle(item)))item=this.dynamicIdle;
    if(waiting&&!silentIdle(item))item=null;
    if(item&&(item.parent!==this.lastEndpoint||item.character!==this.character||
        (item.shot_version&&item.shot_version!==current?.item.shot_version))){
      this.discardIdle(item);item=null;
    }
    // A missing, late or cancelled GPU beat never owns the playback clock.
    // Stock loops are only for the initial scene.
    if(item)this.dynamicIdle=null;
    else if(current?.item.sequence||current?.item.id||current?.breath){
      // Never cross back to the library once a live shot owns the scene.
      let {entry}=current;
      // Replay only the displayed silent beat. It is still the same endpoint,
      // so don't acknowledge another child or restart the speech-parent clock.
      if((current.held||current.breath)&&this.canReplay(current)){
        const next=entry.loopFile&&this.pool.get(entry.loopFile.url);
        if(next&&next!==entry&&!next.mediaError&&next.video.readyState>=2&&
            (!next.item.rendition||!this.liveDLSS.preferRaw(next.item))){
          entry.loopFile=null;
          this.dispose(entry);
          entry=next;
        }else if(entry.item.rendition&&this.liveDLSS?.preferRaw(entry.item)){
          if(!entry.loopFile&&!entry.loopRequest)this.primeLoop();
          else if(next?.mediaError)entry.replayFailed=true;
          return;
        }
        if(entry.loopSelection&&entry.loopSelection.url===entry.item.url)entry.item=entry.loopSelection;
        const v=entry.video;
        const replay=this.current={entry,item:entry.item,state:'idle',started:current.started,replay:true};
        this.state=this.listen?'listening':this.thinking?'thinking':'idle';
        try{
          const rewind=v.ended||current.ended||v.currentTime>=v.duration-.02;
          if(rewind){
            this.outCtx.drawImage(this.scene,0,0);
            replay.fadeMs=340;
            v.currentTime=0;
          }
          await v.play();
          if(this.current===replay)this.primeLoop(true);
          if(rewind&&this.current===replay)this.emit('idle_rewind',{id:entry.item.id});
        }catch{
          if(this.current===replay){entry.replayFailed=true;this.hold()}
        }
        return;
      }
      if(!current.held)return;
      const breath=this.captureBreath(current);
      const item={kind:'tail-breathe',character:this.character,id:current.item.id,shot_version:current.item.shot_version,world_shot:current.item.world_shot,scene_shot:current.item.scene_shot,dialogue_idle:current.item.dialogue_idle};
      this.current={entry:current.entry,item,state:'idle',started:breath.start,breath,motion:current.motion,
                    redrawSource:current.redrawSource||current.item};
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
    if(!(item?.world_shot||item?.scene_shot)||current.fadeMs||(!item.sequence&&item.kind!=='h3idle'))return;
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
    if(this.disconnected||!(this.worldWaiting||this.listen||this.buffering||this.queue.length))return false;
    // Ordinary conversation uses the existing animated breath until a child decodes.
    if(dialogueIdle(current.item))return false;
    // Keep the fixed endpoint for staged shots and world transitions.
    const tail=this.captureBreath(current);
    if(!tail.waiting){
      tail.waiting=true;
      this.sc.drawImage(tail.frame,0,0,this.scene.width,this.scene.height);
      this.emit('world_wait_loop',{parent:this.lastEndpoint,frames:1});
    }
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
    this.clearOpeningWait();
    this.liveDLSS?.reset();
    this.portraitTone?.reset();
    this.previewTicket=null;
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
    this.directSpare?.pause();
    this.directSpare?.remove();
    this.directSpare=null;this.spareReady=false;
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
    this.discardUnpublished();
    this.nextDialogueTail=null;
    this.liveDLSS?.reset();
    this.portraitTone?.reset();
    this.interrupted=null;
    this.cancelSpeechDownloads();
    this.cancelPending();this.queue=[];this.discardIdle();
    this.thinking=false;this.listen=false;this.hold({cancelled:true});this.state='idle';this.playIdle();
    if(this.current?.entry.feed)this.dispose(this.current.entry);
  }
  async acknowledge(){
    this.caption='正在想怎么回答你。';this.thinking=true;await this.playIdle();
  }
  warmHead(){
    const item=this.pendingHead;
    if(!item||this.queue.length||this.switching||this.buffering||this.disconnected)return;
    if(this.directAudio&&!this.spareReady)return;
    this.pendingHead=null;
    if(this.stopped||item.revision!==this.revision||this.performanceMode!=='dialogue'||
       (item.single_stream&&!this.liveDLSS?.nrOff))return;
    this.preload(item).catch(()=>{}); // Approval retries a failed speculative load.
  }
  primeNext(item=this.queue[0]){
    if(this.disconnected||!item||item.kind||this.pool.has(item.url)||this.selections.has(item)||this.speechDownloads.has(item.url))return;
    if(this.buffering||this.queue.length&&this.queue[0]!==item)return;
    const current=this.current,v=current?.entry.video;
    if(this.directAudio&&item.audio!=='none'&&(current?.state!=='speech'||current.held))return;
    if(this.directAudio&&item.audio!=='none'&&(!this.spareReady||item.rendition||item.single_required)){
      // The first reply streams directly. During speech, fetch the successor
      // once as bytes so Safari can reuse its authorized element without a
      // second no-store GET or disturbing the current playback clock.
      this.prefetchNative(item);
      return;
    }
    // Native progressive playback and a second download share the same link.
    // Give the moving clock its remaining bytes before warming its successor.
    if(current&&!current.held&&!v.ended&&v.readyState>0){
      const ranges=v.buffered;
      if(!ranges.length||ranges.end(ranges.length-1)<v.duration-.05)return;
    }
    this.preload(item).catch(e=>{if(e.name!=='AbortError')this.emit('player_error',{message:e.message})});
  }
  async enqueue(item){
    if(this.stopped||this.disconnected||this.recordBoundary)return;
    this.emit('enqueue_received',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,url:item.url,state:this.state});
    if((item.revision===this.revision&&item.sequence<=this.lastSequence)||
       this.queue.some(x=>x.sequence===item.sequence&&x.revision===item.revision)||
       (this.current?.item.sequence===item.sequence&&this.current?.item.revision===item.revision)){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'duplicate'});return;}
    if(item.revision!==this.revision){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'revision_mismatch'});return;}
    if(item.game_target){
      if(this.latestGame?.revision===item.revision&&this.latestGame.sequence>=item.sequence)return;
      this.latestGame={revision:item.revision,sequence:item.sequence};
    }
    if(item.game_target&&!item.playback_epoch){
      // Only legacy, unmetered producers supersede an unstarted file. Each
      // ordered publication on the playback ledger needs its own start.
      // Finish admitting an already loading file. Repeated target replacement
      // on a slow link must not cancel every transfer before its first frame.
      const admitting=this.buffering?.item?.game_target?this.buffering.item:null;
      if(!admitting)this.cancelPending();
      for(const old of this.queue){
        if(old===admitting)continue;
        const entry=this.pool.get(old.url);
        if(entry&&entry!==this.current?.entry)this.dispose(entry);
        const ticket=this.speechDownloads.get(old.url);
        if(ticket){ticket.controller.abort();ticket.resolve?.(null);this.speechDownloads.delete(old.url)}
      }
      this.queue=admitting?[admitting]:[];
      if(this.current)this.current.nativeNext=null;
    }
    this.checkRendition(item);
    // A spoken or director recast can publish while the previous native
    // clip is still playing. Retire that clock without cancelling the new head.
    const previous=this.current?.item.character;
    if(!item.game_target&&item.role==='head'&&previous&&item.character&&previous!==item.character)this.hold({cancelled:true});
    // A speculative media GET can expire before a slow render is approved.
    // Give the published file a fresh request instead of reusing a failed video.
    if(this.pendingHead?.sequence===item.sequence)this.pendingHead=null;
    const early=this.pool?.get(item.url);
    if(early&&early!==this.current?.entry&&(early.mediaError||early.video.error))this.dispose(early);
    else if(early?.item.event==='generating'){
      early.item=item;
      early.approve?.(item);
    }
    if(!this.dynamicIdle?.waitBridge||this.dynamicIdle.id!==item.idle_parent)this.discardIdle();
    if(item.final_segment)this.drained=true;
    if(item.rendition&&!item.game_target&&(!this.progressive||item.nativeFallback))this.downloadSpeech(item);
    else if(!item.game_target&&this.speechStream&&!this.speechStream.sealed)this.speechStream.enqueue(item);
    else if(this.directAudio&&item.role==='continuation')this.prepareSegment(item);
    if(item.game_target||this.progressive)this.primeNext(item);
    else if(!item.rendition&&!this.directAudio&&(!this.speechStream||this.speechStream.sealed)){
      this.preload(item).catch(e=>this.emit('player_error',{message:e.message}));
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
    if(this.directorMode&&state==='idle')return;
    if(this.stopped)return;
    if(state!=='speech'&&item===this.current?.entry.item&&this.liveDLSS?.singleStream){
      item={...item};
      this.playedFiles.add(item);
    }
    // Follow only the exact silent parent chosen for this turn. A
    // stalled or failed element must never hold the queue indefinitely.
    const parent=this.current;
    if(!this.directorMode&&state==='speech'&&item.idle_parent&&parent){
      const v=parent.entry.video;
      const playing=!parent.replay&&!parent.held&&!parent.breath&&!v.ended&&!v.error&&!v.paused&&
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
    let speculative=false;
    if(state==='speech'){
      this.buffering={item,generation,started:performance.now()};this.state='buffering';
      this.emit('preparing',{sequence:item.sequence,revision:item.revision});
    }
    try{
      if(!force||(!this.gameOutput(item)&&this.liveDLSS?.required?.(item))){
        const url=item.url;
        const lookup=this.selectPlayback(item,state==='redraw'||this.playedFiles.has(item));
        if(lookup)await lookup;
        if(generation!==this.playGeneration)return;
        if(url!==item.url)backup=null;
      }
      if(this.checkRendition(item))backup=null;
      // Game uses the approved faststart/Range endpoint directly. Whole-file
      // Blob admission delays decode until the slowest byte has arrived.
      if(!item.kind&&!backup&&(item.nativeFallback||(!this.progressive&&item.rendition&&!item.game_target)))this.downloadSpeech(item);
      const ticket=this.speechDownloads.get(item.url);
      let download=backup;
      if(ticket){
        download=await ticket.ready;
        if(generation!==this.playGeneration||this.speechDownloads.get(item.url)!==ticket)return;
        this.speechDownloads.delete(item.url);
        if(!download&&item.rendition)this.useOriginal(item);
      }
      const entry=await this.preload(item,download,true);
      if(generation!==this.playGeneration){this.emit('play_abandoned',{sequence:item.sequence,reason:'superseded_before_source_ready'});return;}
      // Exchange references only. Reassigning src would lose decoded frames
      // and repeat the authenticated no-store transfer at every boundary.
      if(entry.video===this.directSpare){
        [this.directVideo,this.directSpare]=[this.directSpare,this.directVideo];
      }
      // Reuse the one autoplay preview until interaction. It never carries speech.
      // Safari plays audible idle clips on its gesture-authorized speech element.
      const video=state==='idle'&&this.beforeInteraction?this.autoplayVideo:
        this.directAudio&&((state==='speech'&&item.audio!=='none')||item.audible)?this.directVideo:null;
      if(video&&entry.video!==video){
        const previous=video.h3Entry;
        const {loop,src}=entry.video;
        entry.video.h3Entry=null;entry.video.remove();entry.video=video;entry.persistent=true;
        video.h3Entry=entry;video.loop=loop;video.src=src;video.load();
        if(previous)this.dispose(previous);
      }
      this.loadingEntry=entry;
      if(state==='speech'&&!this.ownsPlayout(item)){this.emit('enqueue_dropped',{sequence:item.sequence,item_revision:item.revision,player_revision:this.revision,reason:'revision_changed_before_play'});return;}
      // The server can approve a clip while the original early GET is
      // still waiting in a proxy. A fresh GET will use the approved item.
      speculative=state==='speech'&&entry.item.event==='generating'&&entry.item!==item&&!entry.blobUrl&&!entry.stream;
      const from=this.current;
      if(entry.feed){
        entry.approve?.(item);
        await entry.feed.ready;
        if(generation!==this.playGeneration||entry.disposed)return;
      }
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
        // An ordered interactive window owns its entire media clock. Seeking
        // through its lead discards runway and can invalidate a warm decoder.
        const start=item.startAt??(item.playback_epoch&&!this.directorMode?0:trim);
        if(entry.video.currentTime!==start)entry.video.currentTime=start;
      }
      // A hot local file may have no buffering interval. Allow up to
      // 240 ms to finish the return; never seek or restart audible media.
      if(state==='speech'&&from?.motion?.at&&from.motion.offset>4&&entry.video.readyState>=2){
        await new Promise(resolve=>setTimeout(resolve,Math.min(240,(from.motion.offset-4)*24)));
        if(generation!==this.playGeneration)return;
      }
      await new Promise((resolve,reject)=>{
        const video=entry.video,start=video.currentTime;
        if(state==='speech'&&item.audio==='none'&&this.beforeInteraction)video.muted=true;
        let interval,timer,slow=false;
        const cleanup=()=>{clearInterval(interval);clearTimeout(timer);video.removeEventListener('playing',playing);video.removeEventListener('canplay',check);video.removeEventListener('timeupdate',check);video.removeEventListener('error',failed);entry.cancelWait=null;entry.retryPlay=null};
        const finish=()=>{cleanup();resolve()};
        const playing=()=>{if(!video.paused&&video.readyState>=2)finish()};
        const failed=()=>{cleanup();reject(Error('视频暂时无法读取，可以停止后再试。'))};
        const check=()=>{
          if(generation!==this.playGeneration||(!video.paused&&video.readyState>=2&&video.currentTime>start+.01))finish();
          else if(entry.feed&&entry.feed.completed===item.sequence&&!document.hidden&&!video.paused){
            // The body has arrived and the element still has not started.
            // Reuse the completed packets, without another public transfer.
            entry.waitSince??=performance.now();
            if(performance.now()-entry.waitSince>1600)entry.feed.fail('decoder start timeout');
          }
          else if(entry.mediaError||(speculative&&slow&&!document.hidden&&!entry.retryPlay&&video.readyState===0))failed();
          else if(entry.retryPlay&&performance.now()-(entry.retryAt||0)>300){entry.retryAt=performance.now();entry.retryPlay()}
        };
        video.addEventListener('playing',playing);video.addEventListener('canplay',check);video.addEventListener('timeupdate',check);video.addEventListener('error',failed);entry.cancelWait=finish;
        interval=setInterval(check,80);
        timer=setTimeout(()=>{slow=true;this.emit('buffer_slow',{sequence:item.sequence});check()},15000);
        // Some Safari versions never settle play() even after playing fires.
        // A slow buffer must keep the queued reply and the current moving visual.
        const attempt=()=>{
          entry.retryPlay=null;
          // Chrome can report canplay with only half a second buffered, then
          // immediately stall even on a sustainable link. Warm a short game
          // runway without waiting for the complete file. Direct-audio Safari
          // still needs play() to drive its decoder before preload events.
          if(!item.kind&&this.progressive&&!this.directAudio&&!entry.stream&&!entry.feed){
            const ranges=video.buffered;
            const ahead=ranges.length?ranges.end(ranges.length-1)-video.currentTime:0;
            const runway=Math.min(1,Math.max(0,item.duration-video.currentTime-.05));
            if(ahead<runway&&!video.error){entry.retryPlay=attempt;return;}
          }
          const sourceAtPlay=entry.feed;
          video.play()?.catch(err=>{
            if(generation!==this.playGeneration||!entry.cancelWait)return;
            if(sourceAtPlay&&entry.feed!==sourceAtPlay)return;
            // Only a rejected, pre-gesture preview may need muted autoplay.
            if(err.name==='NotAllowedError'&&state==='idle'&&this.beforeInteraction&&!this.autoplayVideo){
              this.autoplayVideo=video;entry.persistent=true;
              video.muted=true;
              return attempt();
            }
            if(err.name==='NotAllowedError'&&entry.warm&&video===this.directVideo){
              // A browser can revoke the second grant on source change.
              // Retry on the original element and use bytes from now on.
              [this.directVideo,this.directSpare]=[this.directSpare,this.directVideo];
              this.spareReady=false;
              cleanup();reject(err);return;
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
      this.playedFiles.add(item);
      if(state==='idle')this.primeLoop();
      // Only clips already approved for an append have a stream offset.
      if(state==='speech'&&!entry.stream&&this.queue[0]?.streamOffset>0)this.current.nativeNext=this.queue[0];
      this.startingIdle=null;
      this.state=state==='idle'?(this.listen?'listening':this.thinking?'thinking':'idle'):state;
      // A display replay must not rewind the parent of a subsequent utterance.
      if(state!=='redraw')this.lastEndpoint=item.id||(item.sequence?'speech:'+item.sequence:null);
      if(from&&from.entry!==entry&&(from.item.sequence||from.item.id||from.breath)){
        this.dispose(from.entry);
      }
      if(this.hasFrame&&!entry.openingFrame&&(!from?.item.character||from.item.character===item.character)){
        const tail=from?.motion?.at&&from.breath?.frame;
        this.outCtx.drawImage(tail||this.scene,0,0);
        if(tail&&from.motion.offset)this.current.returning=from.motion;
        this.current.fadeMs=state==='speech'?(from?.state==='speech'&&!bridged?120:240):340;
      }
      this.boundaryPending={from:from?.item.sequence||from?.item.kind||'initial',to:item.sequence||item.kind,
        from_character:from?.item.character,to_character:item.character,state,at_ms:now,
        peak_mae:0,peak_pixel:0,luma_peak:0,samples:0};
      if(state==='redraw'){
        this.emit('redraw_playback',{sequence:item.sequence,seed:item.seed});
        return;
      }
      this.emit('clip_start',{kind:state,motion:item.kind,sequence:item.sequence,character:item.character,
        revision:item.revision,duration:item.duration,media_time:entry.video.currentTime,id:item.id,beat:item.beat,audible:!!item.audible,
        parent:item.parent,idle_source:silentIdle(item)&&item.continuous?'fresh':undefined});
      if(state==='speech'){this.caption=item.text;this.startedReply=true;this.thinking=true}
      else if(state!=='ack')this.caption=this.listen?'我在听，你慢慢说。':this.thinking?'让我想一想…':'想聊些什么？';
    }catch(e){
      if(generation!==this.playGeneration)return;
      if(this.loadingEntry?.stream){this.loadingEntry.stream.fail(e.message);return}
      if(this.directAudio&&!item.kind&&!item.nativeFallback&&!item.rangeFallback&&!this.loadingEntry?.blobUrl){
        if(this.loadingEntry)this.dispose(this.loadingEntry);
        this.loadingEntry=null;item.nativeFallback=true;
        this.emit('progressive_fallback',{sequence:item.sequence,reason:e.message});
        this.downloadSpeech(item);
        return this.play(item,state,true);
      }
      if(!this.gameOutput(item)&&this.liveDLSS?.required?.(item)){
        this.failedItem=item.url;
        this.emit('player_error',{message:'Experimental serial NR paused; retry playback or disable NR',
          sequence:item.sequence,revision:item.revision});
        return;
      }
      if(item.rendition){
        if(this.loadingEntry)this.dispose(this.loadingEntry);
        this.loadingEntry=null;
        this.useOriginal(item);
        return this.play(item,state,true);
      }
      if(speculative&&this.loadingEntry){
        // Retry only the pre-approval source. Keep the queue and last frame.
        this.emit('speech_retry',{sequence:item.sequence,reason:'early media unavailable'});
        this.dispose(this.loadingEntry);this.loadingEntry=null;
        return this.play(item,state,true);
      }
      if(state==='speech'&&this.loadingEntry?.blobUrl&&!item.rangeFallback){
        // Some WebKit ports decode HTTP Range video but reject Blob URLs.
        this.emit('stream_fallback',{reason:'blob unavailable',sequence:item.sequence});
        item.nativeFallback=false;item.rangeFallback=true;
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
  showOpeningFrame(now){
    const pending=this.buffering,entry=this.loadingEntry;
    if(!pending||!entry||entry.stream||pending.generation!==this.playGeneration||
       !this.ownsPlayout(pending.item)||entry.item.url!==pending.item.url)return false;
    if(entry.openingFrame)return true;
    const item=pending.item;
    if(item.role!=='head'||item.audio!=='none'||!item.final_segment||
       (this.current&&!this.current.held&&this.current.item.kind!=='tail-breathe'))return false;
    // Native players can have a drawable first frame long before "playing".
    // Only use the approved queue item. The normal clock still owns played ACKs.
    if(!this.present({entry,item},now))return false;
    entry.openingFrame=true;
    this.previewTicket=null;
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
    if(this.pendingHead)this.warmHead();
    if(this.current?.entry.feed)this.checkLiveProgress(now);
    this.primeNext();
    if(this.speechStream){
      this.advanceStream(now);
      this.checkStreamProgress(now);
    }
    if(this.queue.length&&this.state!=='speech'&&!this.switching&&!this.disconnected&&this.failedItem!==this.queue[0].url)this.play(this.queue[0],'speech');
    const current=this.showOpeningFrame(now)?null:this.current;
    if(current?.nativeNext)this.checkNativeSuccessor(current);
    // A replay can stall without rejecting play(). Release it to the local breath.
    if(current?.replay&&(dialogueIdle(current.item)||this.refreshTicket?.parent===current.item.id)&&!current.held&&!this.switching){
      const v=current.entry.video;
      if(current.replayTime!==v.currentTime){
        current.replayTime=v.currentTime;
        current.replayAt=now;
      }else if(!v.ended&&now-current.replayAt>800){
        current.entry.replayFailed=true;
        this.hold();
      }
    }
    let presented=false;
    const shouldAdvance=current&&!current.breath&&!current.held&&!this.switching&&
      (current.ended||current.entry.video.ended);
    const moving=!this.directorMode&&(current?.breath||current?.held)&&!this.canReplay(current)&&this.drawWait(current,now);
    if(current?.breath&&!current.held){
      if(!this.directorMode&&!moving)this.drawBreath(current.breath,now);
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
    }else if(!this.directorMode&&!moving&&current?.held&&now-current.heldAt>70){
      this.showStandby(now);
    }
    // Measurements use the character image only, BEFORE text/clock overlays.
    if(this.hasFrame&&now-this.lastSample>=25){
      const fallback=!!(current?.held||current?.breath||this.standby);
      if(fallback&&this.recording)this.fallbackSeconds+=(now-this.lastSample)/1000;
      this.measure(now,fallback);this.lastSample=now}
    if(this.hasFrame){
      if(this.openingWait)this.clearOpeningWait();
      const enhanced=this.liveDLSS?.frame(presented?current:null,now);
      // Keep source-size dissolve, continuity and analysis surfaces untouched.
      // On a missed deadline draw the original into the same display surface.
      const scale=this.liveDLSS?.scaled||1;
      if(this.canvas.width!==this.scene.width*scale||this.canvas.height!==this.scene.height*scale){
        this.canvas.width=this.scene.width*scale;
        this.canvas.height=this.scene.height*scale;
      }
      if(enhanced){
        try{this.ctx.drawImage(enhanced,0,0)}
        catch{
          this.liveDLSS.fail('worker');
          this.ctx.drawImage(this.scene,0,0,this.canvas.width,this.canvas.height);
        }
      }else if(scale>1)this.ctx.drawImage(this.scene,0,0,this.canvas.width,this.canvas.height);
      else this.ctx.drawImage(this.scene,0,0);
      if(this.performanceMode!=='game')this.portraitTone?.paint(presented?current:null);
    }
    if(presented&&current.state==='speech'&&!current.firstFrame){
      current.firstFrame=true;this.emit('first_frame',{sequence:current.item.sequence,at_ms:now,
        media_time:this.mediaTime(current),method:'requestAnimationFrame canvas draw'});
    }
    this.playhead(now);
    if(shouldAdvance&&current===this.current){
      if(current.state==='speech'&&current.item.revision===this.revision&&
          (current.item.final_segment??this.drained)&&!this.queue.length)this.thinking=false;
      this.hold();
      if(this.queue.length&&!this.disconnected)this.play(this.queue[0],'speech');
    }
    if(!this.directorMode&&current&&!this.switching&&!this.disconnected&&!this.queue.length&&
       (current.held||(current.breath&&this.canReplay(current))||
        ((current.breath||current.replay||current.entry.video.loop)&&this.dynamicIdle)))this.playIdle();
    if(now-this.lastHeartbeat>1000){
      this.emit('heartbeat',{state:this.state,sequence:current?.item.sequence,character:current?.item.character,
        buffer_s:this.bufferedSeconds(),max_static_s:this.maxStatic,
        fallback_seconds:this.fallbackSeconds,media_time:current?.entry.video.currentTime||0});
      this.lastHeartbeat=now;
    }
    this.animation=requestAnimationFrame(t=>this.tick(t));
  }
  bufferedSeconds(){
    const current=this.current;
    let total=0;
    if(current?.state==='speech'&&!current.held){
      total=contiguous(current.entry.video);
      if(current.entry.stream||total+current.entry.video.currentTime<current.item.duration-.05)return total;
    }
    for(const item of this.queue){
      const video=this.pool.get(item.url)?.video;
      const seconds=contiguous(video,item.startAt||0);
      total+=seconds;
      if(seconds+(item.startAt||0)<item.duration-.05)break;
    }
    return total;
  }
  playhead(now){
    const current=this.current,item=current?.item;
    if(!item?.playback_epoch||item.revision!==this.revision)return;
    const position=Math.max(0,Math.min(item.duration,this.mediaTime(current)));
    let clock=this.playbackClock;
    if(!clock||clock.epoch!==item.playback_epoch)clock=this.playbackClock={epoch:item.playback_epoch,played:0,key:null,position:0,sent:-Infinity};
    const changed=clock.key!==item.playback_key;
    const video=current.entry.video;
    if(!current.held&&!video.seeking&&(!video.paused||video.ended))
      clock.played+=Math.max(0,position-(changed?(item.startAt||0):clock.position));
    clock.key=item.playback_key;clock.position=position;
    if(!changed&&now-clock.sent<1000)return;
    clock.sent=now;
    const ahead=contiguous(video,position);
    const slow_link=this.performanceMode==='game'&&!current.held&&
      (video.readyState<3||(!changed&&ahead<Math.min(1,item.duration-position-.05)));
    this.emit('playhead',{playback_epoch:clock.epoch,playback_key:item.playback_key,sequence:item.sequence,revision:this.revision,
      played_s:clock.played,position,slow_link,ahead_s:ahead,delivery_kbps:current.entry.feed?this.deliveryKbps:undefined,
      playing:!current.held&&!video.paused&&!video.ended&&video.readyState>=2});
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

