"""Publish the short head first. Quality/ASR observe; never regenerate."""
import asyncio,hashlib,time,os,tempfile
from pathlib import Path
from . import refresh,language,media,latent,native_asr,idle,director,storage,dialogue,postprocess
from .gpu_guard import guard
from . import worldcam, engine, sana

def sana_payload(shot,character,seed):
    fields=shot['fields']
    camera=shot.get('camera')
    if fields.get('world') and camera:
        camera=worldcam.movement(fields,camera)
    cues=[director.describe(fields,character),camera,fields.get('active_action'),shot.get('action')]
    if shot.get('action_mode')=='stop':
        cues.append('The lead pauses in place.' if fields.get('world') else director.REST)
    visual=' '.join(cue.rstrip(' .')+'.' for cue in cues if cue)
    return dict(prompt=visual,sound=shot.get('sound'),size=engine.size(),frames=latent.WINDOW,
                seed=seed,steps=4,crf=19,audio='soundscape')

def inspect_native(path,count,overlap=latent.OVERLAP):
    start=time.perf_counter();frames=media.frames_from(path);decoded=time.perf_counter()
    q=media.inspect(frames);q['reasons']=[];q['seams']=[]
    if q['max_near_static_s']>=2:q['reasons'].append('static >= 2 seconds')
    if q['frame_diff_peak']>.06:q['reasons'].append('abrupt frame change')
    for k in range(1,count):
        begin=k*(latent.WINDOW-overlap);end=begin+overlap
        peak=max(q['frame_differences'][begin-9:end+8])
        q['seams'].append({'start_frame':begin,'end_frame':end,'peak_mae':peak})
        if peak>.035:q['reasons'].append(f'latent seam {k} appearance jump')
    q['thresholds']={'frame_diff_peak':.06,'seam_peak_mae':.035,'static_s':2}
    q['qc_s']=time.perf_counter()-start;q['blocking']=False
    q['timing']={'h264_decode_s':decoded-start,'frame_metrics_s':time.perf_counter()-decoded,
                'face_identity_gate_s':None,'video_transcode_s':0}
    return q

def batches(texts,mode=None):
    mode=mode or os.getenv('H3_WINDOW_MODE','chain124')
    if mode=='chain124':return [[text] for text in texts]
    if mode not in ('legacy226','continuation175'):raise ValueError('未知视频窗口模式')
    return [texts[:1]]+[texts[i:i+2] for i in range(1,len(texts),2)] if texts else []

async def record_diagnostics(s,trace,stem,out,texts,prepared,result,seq,revision):
    try:
        async def qc():
            with trace.span('visual_qc',sequence=seq,blocking=False):
                return await asyncio.to_thread(inspect_native,out,len(texts),result.get('window_overlap',latent.OVERLAP))
        async def asr():
            if sana.ENABLED:return {'exact':None,'skipped':'soundscape'}
            if not any(texts):
                return {'exact':None,'skipped':'effects_only' if 'samples' in prepared else 'directed_silence'}
            with trace.span('asr_total',sequence=seq,blocking=False):
                return await native_asr.verify(out,texts,prepared)
        quality,check=await asyncio.gather(qc(),asr(),return_exceptions=True)
        if isinstance(quality,BaseException):quality={'reasons':[],'diagnostic_error':str(quality),'blocking':False}
        if isinstance(check,BaseException):check={'exact':None,'diagnostic_error':str(check),'blocking':False}
        if check.get('exact') is False:quality['reasons'].append('ASR transcript mismatch')
        quality.update(accepted=True,blocking=False)
        data=[{'attempt':0,'quality':quality,'asr':check,'render':result,'policy':'observe_only','published_before_diagnostics':True}]
        await storage.run(storage.atomic_json,stem.with_suffix('.quality.json'),data)
        s.emit('quality_diagnostic',sequence=seq,revision=revision,quality=quality,asr=check,blocking=False,retry=False)
        await storage.run(storage.atomic_json,stem.with_suffix('.diagnostics.profile.json'),trace.export())
    except Exception as e:s.emit('diagnostic_error',sequence=seq,revision=revision,message=str(e),blocking=False)

async def worker(s):
    from .server import ROOT,TELA,gpu_lock,character,stamp
    from . import pipeline,timeline
    while not s.closed:
        if not s.texts or not s.done or len(s.pipeline_outstanding)>=2:
            await asyncio.sleep(.02);continue
        revision,text=s.texts.popleft()
        if revision!=s.revision:continue
        trace=s.trace;trace.mark('worker_dequeued')
        parts=s.directed_parts
        record=s.shot_record
        s.directed_parts=s.shot_record=None
        chunks=batches(parts,'chain124')
        window_mode='single_pass' if sana.ENABLED else 'chain124'
        # A validated spoken answer is one finite render plan. The mobile
        # played ACK can release pending metadata, but cannot gate the next
        # render. Latent handoff still requires the exact previous output.
        cutscene=bool(parts[0]['shot'].get('cutscene'))
        continuous_audio=not sana.ENABLED and len(chunks)>1 and all(p['text'] or (
            p['shot'].get('cutscene') and not director.is_silent(p['shot'],p['text'])) for p in parts)
        capacity=len(chunks) if continuous_audio or cutscene else 2
        cid=record['preset']
        changing=cid!=s.cid
        c=record.get('guest') or character(cid)
        s.active_render=True
        s.pipeline_error=None
        published=[]
        anchor=director.tail(record)
        from . import handoff
        kind=handoff.mode()
        compact=dialogue.compact_windows(parts) if continuous_audio and kind=='latent' else set()
        use_context=kind!='off'
        if not changing and (anchor or use_context) and s.idle_anchor and getattr(s,'anchor_version',None)==record['version']:
            anchor=s.idle_anchor
        if not changing and getattr(s,'reply_parent',None):
            anchor=s.reply_parent
            s.reply_parent=None
        version=record['version']
        overlap=(continuous_audio and kind=='latent' and not changing
                 and os.getenv('H3_PUBLISH_OVERLAP','1')=='1'
                 and any(pipeline.same_shot(x[0]['shot'],y[0]['shot'])
                         for x,y in zip(chunks,chunks[1:])))
        ahead=stage=uncommitted=None
        promoted=[]
        work=s.directory
        suffix='.mp4' if sana.ENABLED else '.attempt0.h3.mp4'

        async def render(index,seq,anchor,candidate=None):
            # Child can start on the pending version. The only version
            # transition accepted while it runs is our own synchronous commit.
            chunk=chunks[index]
            shot=chunk[0]['shot']
            texts=[p['text'] for p in chunk]
            silent=director.is_silent(shot,texts[0])
            stem=work/f'{seq:04d}'
            start=stamp()
            deferred=[]
            def report(name,**values):
                if candidate is None:
                    s.emit(name,**values)
                else:
                    deferred.append((name,values))
            directed=director.motion(shot) or bool(shot['camera']) or shot['changed']
            seed=s.seed if s.seed is not None else int.from_bytes(os.urandom(4),'big') % 2147483647
            async def assemble_h3():
                continuity=None
                # Pose and sustained-action changes still get the full window.
                # Only a real appearance/set change resets the source.
                cut=changing or shot['reset'] or shot['changed']
                reference=None if cut else anchor
                world_scope = worldcam.scope(cid, shot['fields'])
                if world_scope:
                    if changing or (candidate is None and not worldcam.trusted(reference, world_scope, engine.size())):
                        reference = None
                elif not reference and c.get('image'):
                    reference=latent.portrait_path(ROOT/'characters/images'/c['image'])
                subject=c.get('h3_subject','person')
                delivery = ''
                if not world_scope and len(chunks)>1 and not cutscene and not silent and shot.get('vocal','speech')=='speech':
                    delivery = ('Continuous shot. Natural expressive gestures in time with speech. '
                                f"Calm measured {language.SPOKEN[shot.get('language','zh')]}, same voice and tone, precise lip sync. "
                                'Speaking continuously from the opening frame through the very end, '
                                'with even syllable spacing and natural phrasing.')
                dbg=getattr(s,'debug',{}) or {}
                payload=latent.request(texts,reference,subject=subject,visual=delivery,
                    seed=seed,
                    directions=[shot],character=c,debug=dbg)
                if cut and world_scope and not changing and index == 0 and kind == 'latent' and candidate is None:
                    worldcam.edit_layout(payload, cid, record['fields'], shot, anchor)
                if not directed and not silent:
                    # The short head discards two fresh frames and provides
                    # less playback time than the next render + publication.
                    # Use the existing full window for a sustained answer.
                    payload['frames']=latent.WINDOW if len(chunks)>1 else latent.head_frames()
                transcript_hash=latent.validate(payload,texts,[shot.get('language','zh')],
                    effects=cutscene and not silent and not any(texts))
                if not world_scope and anchor and (not cut if handoff.DWD else not directed):
                    payload['first_frame']=str(anchor)
                if not payload['refs']:
                    payload.pop('refs')
                if use_context:
                    parent=anchor if reference and not cut else None
                    if candidate is None:
                        continuity=await storage.run(handoff.condition,payload,parent,kind)
                    else:
                        data,ref,pending=candidate
                        continuity=handoff.candidate(payload,parent,data)
                    if index in compact and continuity=='latent' and not directed:
                        # A complete 124-frame render minus the handoff
                        # prefix. Keep every new frame at its original fps.
                        payload['frames'],payload['_publish_frames']=handoff.WINDOWS[102]
                    if continuity=='latent':
                        payload['prompt']=director.pose_framing(shot)+payload['prompt']
                    handoff.plan_anchor(s,payload)
                    if refresh.active(payload):
                        await asyncio.to_thread(refresh.plan, s, payload,
                            pending=pending if candidate is not None else None,
                            scope=refresh.scope(cid,shot['fields']))
                    if candidate is not None and '_anchor' in payload:
                        payload['_anchor']['reference']=ref
                    if continuity!='bootstrap':reference=None
                report('speech_anchor',sequence=seq,first_frame=payload.get('first_frame'),
                       portrait=str(reference) if reference else None)
                return payload,transcript_hash,reference,continuity
            with trace.span(engine.NAME+'_prompt_assembly',sequence=seq):
                if sana.ENABLED:
                    payload=sana_payload(shot,c,seed)
                    transcript_hash=hashlib.sha256(''.join(texts).encode()).hexdigest()
                    reference=continuity=None
                else:
                    payload,transcript_hash,reference,continuity=await assemble_h3()
            out=stem.with_suffix(suffix)
            await pipeline.settle(storage.run(storage.atomic_json,out.with_suffix('.request.json'),handoff.request_log(payload)))
            queued=time.perf_counter()
            async with gpu_lock:
                trace.add('app_gpu_queue',queued,time.perf_counter(),sequence=seq)
                if s.closed or s.revision!=revision:raise media.Superseded()
                if director.load(s)['version']!=version:
                    raise ValueError('其他会话已更改画面。')
                with trace.span('gpu_guard_preflight',sequence=seq):snapshot=await guard.ensure()
                report('gpu_guard',**snapshot)
                rendered=time.perf_counter()
                options={}
                if (overlap and os.getenv('H3_EARLY_TAIL')=='1' and index+1<len(chunks)
                        and pipeline.same_shot(shot,chunks[index+1][0]['shot'])):
                    options['early']=True
                result=await media.render(TELA,payload,out,lambda stage,h:report('render_health',sequence=seq,stage=stage,vram_free_mb=h.get('vram_free_mb'),degraded_reason=h.get('residency',{}).get('degraded_reason'),health=h),session_id=s.id,cancelled=lambda:s.closed or s.revision!=revision or director.load(s)['version']!=version,**options)
            trace.add('sana25_http_total' if sana.ENABLED else 'tela_http_total',rendered,time.perf_counter(),sequence=seq,device='net',tela=result['job'].get('tela'))
            payload.pop('_candidate',None)
            return start,payload,result,transcript_hash,reference,directed,continuity,deferred

        try:
            if overlap:
                cache=ROOT/'handoff-cache'
                try:
                    cache.mkdir(exist_ok=True)
                    stage=tempfile.TemporaryDirectory(prefix='render-',dir=cache)
                    work=Path(stage.name)
                except OSError as exc:
                    # Still before the first submission. Never retry a render.
                    overlap=False
                    s.emit('publish_serial',reason=type(exc).__name__)
            for index,chunk in enumerate(chunks):
                if not await pipeline.reserve(s,revision,capacity):break
                s.sequence+=1;seq=s.sequence;s.pipeline_outstanding.add(seq)
                stem=s.directory/f'{seq:04d}';texts=[p['text'] for p in chunk]
                shot=chunk[0]['shot']
                silent=director.is_silent(shot, texts[0])
                audio='soundscape' if sana.ENABLED else 'none' if silent else 'generate'
                s.emit('generating',sequence=seq,text=''.join(texts),character=cid,audio=audio,tts_calls=0,
                    segment_index=index+1,segment_count=len(chunks),
                    **({'cutscene':True} if cutscene else {}),
                    continuous_audio=continuous_audio,compact_count=len(compact),
                    role='head' if index==0 else 'continuation',quality_policy='observe_only')
                prefetched=ahead is not None
                start,payload,result,transcript_hash,reference,directed,continuity,deferred=await (
                    ahead if prefetched else render(index,seq,anchor))
                ahead=None
                if s.closed or s.revision!=revision:break
                for name,values in deferred:s.emit(name,**values)
                raw=work/stem.name
                out=raw.with_suffix(suffix)
                final=raw.with_suffix('.mp4')
                if sana.ENABLED:
                    payload.update(frames=result['frames'],prompt=result['prompt'])
                result['window_overlap']=payload.get('window_overlap',0 if handoff.DWD or sana.ENABLED else latent.OVERLAP)
                samples=result['queue_observation']['samples'];running=next((x['epoch'] for x in samples if x['status']=='in_progress'),samples[0]['epoch'])
                timeline.emit('sana25_job_active' if sana.ENABLED else 'tela_job_active',running,samples[-1]['epoch'],'gpu',session=s.id,revision=revision,sequence=seq,measurement='observed job window, includes host encode/decode; not CUDA kernel timestamps')
                s.emit('render_attempt',sequence=seq,attempt=0,audio=audio,tts_calls=0,window_count=len(texts),health_before=result['health_before'],health_after=result['health_after'],tela=result['job'].get('tela',{}))
                if s.closed or s.revision!=revision:break
                tail_path=stem.with_suffix('.tail.png')
                frames,skip=handoff.publication(payload)
                entry = not sana.ENABLED and 'entry_frames' in shot
                if entry:
                    frames = min(frames, shot['entry_frames'])
                if (overlap and index+1<len(chunks) and len(s.pipeline_outstanding)<capacity
                        and pipeline.same_shot(shot,chunks[index+1][0]['shot'])):
                    ref=result.get('anchor_reference',s.anchor_refs.get(payload.get('_context')))
                    ahead=asyncio.create_task(render(index+1,seq+1,tail_path,(result['tail_bytes'],ref,
                        refresh.successor(payload,tail_path,result['tail_bytes']))))
                if result.get('pending_media'):
                    # Start the next inference from the verified candidate, then
                    # join the native writer. A failure cancels ahead in finally.
                    with trace.span('native_writer_wait',sequence=seq):
                        await media.finish_native_media(TELA,result,out)
                    if s.closed or s.revision!=revision:break
                if stage:
                    uncommitted=tail_path
                preview=pipeline.cpu(trace,'anchor_decode',idle.tail,out,raw.with_suffix('.tail.png'),sequence=seq)
                if sana.ENABLED:
                    await pipeline.settle(preview)
                    prepared=dict(audio_onset_s=None,crf=payload['crf'])
                else:
                    _,prepared=await pipeline.settle(preview,
                        pipeline.publish(s,trace,seq,revision,out,final,target=frames,skip=skip,silent=silent,entry=entry,
                                         post=postprocess.paths(payload,tail_path),crf=payload['crf']))
                if prepared is None or s.closed or s.revision!=revision:break
                if use_context:
                    marker=raw.with_suffix('.tail.handoff')
                    await pipeline.settle(storage.run(handoff.save,tail_path,kind,out,result,payload['size'],marker,worldcam.scope(cid,shot['fields'])))
                if s.closed or s.revision!=revision:break
                if director.load(s)['version']!=version:raise media.Superseded()
                if s.pipeline_error:raise s.pipeline_error
                if stage:
                    # No await from promotion through version commit.
                    for file in work.glob(stem.name+'.*'):
                        promoted.append(file.rename(s.directory/file.name))
                    out=s.directory/out.name
                    final=s.directory/final.name
                saved=director.commit(s,version,cid,shot['fields'],tail_path,record.get('guest'))
                uncommitted=None
                promoted.clear()
                if use_context:
                    handoff.remember_anchor(s,payload,tail_path,result)
                    refresh.commit(s,payload,tail_path,seq,result['job'].get('id'))
                if changing:
                    previous=s.cid
                    s.cid=cid
                    s.role_name=c['prompt_name']
                    s.history.clear()
                    s.anchor_refs.clear()
                    s.emit('role_changed',previous=previous,character=cid)
                    s.apply_language(record['pending_language'])
                    changing=False
                version=saved['version']
                s.idle_anchor=str(tail_path)
                s.anchor_version=version
                ready=stamp()
                delta = ''.join(texts)
                if published and language.needs_space(published[-1], delta):
                    delta = ' ' + delta
                published.append(delta)
                # A visual edit (including silence) keeps the same speaker's dialogue.
                # The role-change branch above is the context boundary.
                s.emit('reply_delta',text=delta)
                event=dict(sequence=seq,character=cid,role_name=c['prompt_name'],text=''.join(texts),texts=texts,revision=revision,
                    url=f'/media/{s.id}/{final.name}',duration=frames/24,frames=frames,native_frames=prepared.get('native_frames',frames),transcript_sha256=transcript_hash,
                    audio=audio,tts_calls=0,attempts=1,quality_policy='observe_only',diagnostics_pending=True,
                    director_prompt=director.prompt_info(payload,shot['fields'],seq,'head' if index==0 else 'continuation',shot),
                    role='head' if index==0 else 'continuation',window_count=len(texts),continuity='raw_tail_anchor' if payload.get('first_frame') else 'reference' if reference else 'text_to_video',
                    cross_chunk_continuity='raw_tail_anchor' if payload.get('first_frame') else 'directed_cut',window_mode=window_mode,
                    video_vae_decode_passes_per_attempt=1,pixel_composite=False,decoded_frame_feedback_encodes=1 if index else 0,
                    render_s=result['http_wall_s'],total_s=ready-start,request_latency_s=ready-s.request_at,segment_ready_at=ready,
                    vram_free_mb=result['health_before'].get('vram_free_mb'),degraded_reason=result['health_before'].get('residency',{}).get('degraded_reason'),
                    health_before=result['health_before'],health_after=result['health_after'],tela=result['job'].get('tela'),
                    audio_onset_s=prepared['audio_onset_s'],
                    quiet_lead_s=prepared.get('quiet_lead_s',0.) if not directed else 0.,
                    outfit_only=False,
                    segment_index=index+1,segment_count=len(chunks),estimated_s=chunk[0].get('estimated_s'),
                    final_segment=index+1==len(chunks),
                    shot_version=version,hold_visual=bool(shot['fields'].keys() - {'identity'}) or index+1<len(chunks),pipeline_depth=2 if ahead else 1,prefetched=prefetched)
                if sana.ENABLED:
                    event.update(engine=engine.NAME,handoff='off',decoded_frame_feedback_encodes=0,
                                 cross_chunk_continuity='off')
                if handoff.DWD:
                    event.update(dwd=True,window_mode='single_pass',video_vae_decode_passes_per_attempt=0,
                                 decoded_frame_feedback_encodes=int('first_frame' in payload))
                if shot['fields'].get('world'):
                    event['world_shot']=True
                elif director.staged(shot['fields'],cid) and kind=='latent':
                    event['scene_shot']=True
                if (index==0 and continuity=='latent' and (event.get('world_shot') or event.get('scene_shot'))
                        and Path(anchor).parent!=s.directory):
                    event['idle_parent']=Path(anchor).name.split('.')[0]
                if use_context:
                    event['handoff']=kind
                    event['handoff_input']=continuity
                    if skip:
                        event.update(render_frames=payload['frames'],skip_frames=skip,prefix_steps=handoff.PREFIX_STEPS)
                    if continuity!='bootstrap':
                        event.update(continuity=continuity,cross_chunk_continuity=continuity,
                                     decoded_frame_feedback_encodes=int(kind=='video'))
                if 'crf' in prepared:event['crf']=prepared['crf']
                if 'postprocess' in prepared:event['postprocess']=prepared['postprocess']
                if 'subtitle_repair' in prepared:
                    event['subtitle_repair']=prepared['subtitle_repair']
                    event['pixel_composite']=bool(prepared['subtitle_repair'].get('frames'))
                trace.mark('segment_ready',sequence=seq);event['profile']=trace.export();s.pending[seq]=event;s.emit('segment',**event)
                await storage.run(storage.atomic_json,stem.with_suffix('.profile.json'),event['profile'])
                task=asyncio.create_task(record_diagnostics(s,trace,stem,final if skip or entry else out,texts,prepared,result,seq,revision));s.diagnostic_tasks.add(task);task.add_done_callback(s.diagnostic_tasks.discard)
                anchor=tail_path
            if published and s.revision==revision:
                s.history=(s.history+[{'role':'user','content':s.last_user},
                                      {'role':'assistant','content':''.join(published)}])[-12:]
                s.history_version=version
        except media.Superseded:
            if not s.closed and s.revision==revision:
                s.emit('error',stage='superseded',message='另一会话已更新画面。')
        except pipeline.EmptyAudio as e:
            if s.revision==revision:s.emit('error',stage='audio_empty',revision=revision,message=str(e),automatic_retry=False)
        except Exception as e:
            if s.revision==revision:
                detail=str(e).strip() or f'本段生成中断（{type(e).__name__}），请确认引擎状态后重试。'
                s.emit('error',stage='native_render',revision=revision,message=detail,
                       error_type=type(e).__name__,automatic_retry=False)
        finally:
            if ahead is not None:
                ahead.cancel()
                await asyncio.gather(ahead,return_exceptions=True)
            if stage:
                if uncommitted:
                    ctx=handoff.context_path(uncommitted,'latent')
                    for path in [ctx,ctx.with_suffix('.soft.npz'),*promoted]:
                        path.unlink(missing_ok=True)
                stage.cleanup()
            if s.revision==revision:
                for seq in list(s.pipeline_outstanding):
                    if seq not in s.pending:s.pipeline_outstanding.discard(seq)
            s.pipeline_signal.set();s.active_render=False
            if published and not s.closed and s.revision==revision and event['final_segment']:
                idle.after_speech(s,event)
