"""Publish the short head first. Quality/ASR observe; never regenerate."""
import asyncio,time,os,tempfile
from pathlib import Path
from . import refresh,language,media,latent,native_asr,idle,director,storage,dialogue,postprocess
from .gpu_guard import guard
from .gpu_perf import GpuSampler
from .profiling import record_history, segment_perf
from . import game_player, worldcam, engine, h3_prompt, performance, character_pack, role_cards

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
        profile=trace.export()
        timings=segment_perf(dict(sequence=seq,profile=profile))
        perf={k:timings[k] for k in ('asr_total_ms','visual_qc_ms') if k in timings}
        s.emit('quality_diagnostic',sequence=seq,revision=revision,quality=quality,asr=check,blocking=False,retry=False,perf=perf)
        await storage.run(storage.atomic_json,stem.with_suffix('.diagnostics.profile.json'),profile)
    except Exception as e:s.emit('diagnostic_error',sequence=seq,revision=revision,message=str(e),blocking=False)

async def worker(s):
    from .server import ROOT,TELA,gpu_lock,character,stamp,renditions
    from . import single_stream
    from . import pipeline,timeline,visuals,recordings,lifecycle,game_turn,orientation,command_continuation
    notify=os.getenv('H3_WORKER_NOTIFY','1')=='1'
    while not s.closed:
        if (s.root_pending or s.mode_cut_pending) and not recordings.busy(s):
            try:
                if s.root_pending:
                    s.root_pending = False
                    recordings.request_root(s, settings=True)
                elif s.mode_cut_pending:
                    s.mode_cut_pending = False
                    visuals.clear_tail(s, director.load(s), force=True, reason='mode_change')
            except (OSError, ValueError) as exc:
                s.mode_cut_pending = False
                s.emit('error', stage='visual_reset', message=str(exc))
        wait = .2
        turns = getattr(s, 'game_turns', None)
        if turns and not s.root_pending and not s.mode_cut_pending:
            if not turns.dispatch():
                turns.advance()
        if getattr(s, 'control_pending', None):
            try:
                wait = command_continuation.dispatch(s)
            except (OSError, KeyError, ValueError) as exc:
                s.emit('error', stage='control_render', message=str(exc))
        game_job = bool((s.shot_record or {}).get('game_target'))
        if s.texts:
            from .playback_clock import ledger
            clock=ledger(s)
            if not clock.reserve('segment:'+str(s.sequence+1)):
                s.pipeline_signal.clear()
                try:await asyncio.wait_for(s.pipeline_signal.wait(),.2)
                except asyncio.TimeoutError:pass
                continue
        if (not s.texts or (not game_job and len(s.pipeline_outstanding)>=2) or
                (not s.done and 'first_segment_final' not in (s.shot_record or {}))):
            if notify:
                # Queue changes and played ACKs run on this loop. No producer
                # can interleave the readiness check and the clear above await.
                s.pipeline_signal.clear()
                try:await asyncio.wait_for(s.pipeline_signal.wait(),wait)
                except asyncio.TimeoutError:pass
            else:
                await asyncio.sleep(.02)
            continue
        revision,text=s.texts.popleft()
        if revision!=s.revision:continue
        trace=s.trace;trace.mark('worker_dequeued')
        parts=s.directed_parts
        record=s.shot_record
        take=getattr(s,'recording',None)
        opening=record.get('recording_opening',False)
        control=record.get('control_render')
        if (control and not opening) or record.get('switch_opening'):
            # A live adjustment is not another directed take in the recording.
            take = None
        take_seconds = record.get('take_seconds')
        take_info = {'take_seconds': take_seconds} if take_seconds else {}
        s.directed_parts=s.shot_record=None
        preview = opening and record.get('director_preview', False)
        preview_owner = take if preview else None
        if preview:
            if s.performance_mode != 'director' or not take:
                continue
            # Publish a visible window without admitting it to the archive.
            take_info['director_preview'] = True
            take = None
        gate=record.get('first_segment_final')
        if gate is not None and gate.done() and gate.result() is None:
            continue
        window_mode='chain124'
        chunks=batches(parts,window_mode)
        # A validated spoken answer is one finite render plan. The mobile
        # played ACK can release pending metadata, but cannot gate the next
        # render. Latent handoff still requires the exact previous output.
        cutscene=bool(parts[0]['shot'].get('cutscene'))
        cid=record['preset']
        changing=cid!=s.cid
        c=role_cards.renderable(record.get('guest') or character(cid), record['fields'])
        s.active_render=True
        if parts[0]['shot']['fields'].get('world') and not record['fields'].get('world'):
            s.entering_world = revision
        s.pipeline_error=None
        published=[]
        anchor=director.tail(record)
        from . import handoff
        kind=handoff.mode()
        # A serial profile installed on the service does not imply that this
        # session selected it. Keep the raw path eligible for writer overlap.
        def serial_output():
            return single_stream.serial() and single_stream.enabled(s)

        post_overlap=kind=='latent' and os.getenv('H3_POST_OVERLAP')=='1' and not serial_output()
        # Honour an explicit writer override, including 0. Split Tela can
        # return an immutable tensor while its CPU writer still owns the MP4.
        early_tail=os.getenv('H3_EARLY_TAIL',
            '1' if post_overlap and os.getenv('H3_SPLIT_HISTORY')=='1' else '0')=='1'
        use_context=kind!='off'
        reuse_parent = not (take_seconds or take or changing or record.get('identity_refresh'))
        if reuse_parent and (anchor or use_context) and s.idle_anchor and getattr(s,'anchor_version',None)==record['version']:
            anchor=s.idle_anchor
        if record.get('identity_refresh'):
            s.reply_parent = None
        if reuse_parent and getattr(s,'reply_parent',None):
            anchor=s.reply_parent
            s.reply_parent=None
        initial_image = anchor
        version=record['version']
        multi=gate is not None or len(chunks)>1
        level_speech = (multi and not take and not changing and not cutscene
                        and getattr(s, 'dialogue_balance', False) and s.performance_mode == 'dialogue')
        # The first window is never compacted. Tail scheduling needs the full plan.
        compact=set()
        overlap=False
        idle_ahead=ahead=stage=uncommitted=None
        promoted=[]
        gpu_samplers={}
        work=s.directory

        def replaced():
            # A directed recast can still be rendering when the slot changes.
            return c.get('temporary') and character(cid) is not c

        def preview_ended():
            return preview and (s.recording is not preview_owner or s.performance_mode != 'director')

        def cancelled():
            return (s.closed or s.revision!=revision or replaced() or
                    (game_job and (not turns or not turns.current())) or
                    preview_ended() or
                    (gate is not None and gate.done() and gate.result() is None) or
                    director.load(s)['version']!=version)

        async def render(index,seq,anchor,candidate=None):
            from . import playback_clock
            if not await playback_clock.reserve(s,'segment:'+str(seq),cancelled):
                raise media.Superseded()
            # Child can start on the pending version. The only version
            # transition accepted while it runs is our own synchronous commit.
            chunk=chunks[index]
            shot=chunk[0]['shot']
            if shot.get('fields', {}).get('pose_view'):
                from . import pose_view
                shot=pose_view.direct(shot)
                chunk[0]['shot']=shot
            texts=[p['text'] for p in chunk]
            silent=director.is_silent(shot,texts[0])
            stem=work/f'{seq:04d}'
            start=stamp()
            continuity=None
            deferred=[]
            def report(name,**values):
                if candidate is None:
                    s.emit(name,**values)
                else:
                    deferred.append((name,values))
            with trace.span('h3_prompt_assembly',sequence=seq):
                edits=shot.get('edits', {})
                new_crop=director.lens.directed(shot)
                wardrobe=director.wardrobe_edit(edits)
                directed=director.motion(shot) or shot['changed'] or new_crop
                previous = chunks[index-1][0]['shot']['fields'] if index else record['fields']
                camera_cut = director.lens.needs_cut(previous, shot)
                moving_camera = director.lens.moving(shot['fields'])
                new_look = visuals.style_change(previous, shot)
                if new_look:
                    # This also covers a private streaming head before the reset commits.
                    anchor = None
                cut=changing or shot['reset'] or shot['changed'] or camera_cut or new_look
                reference=None if cut else anchor
                world_scope = worldcam.scope(cid, shot['fields'])
                # The loop has already removed parents at real boundaries.
                # An edit such as moving a prop must not break a continuous take.
                reframe = (shot.get('camera_reset') and not new_look and not camera_cut
                           and not changing and not shot.get('reset'))
                frame_parent = anchor if take_seconds or reframe else None
                hidden = game_player.hidden(shot['fields'])
                if reframe and not hidden and not frame_parent and not c.get('ref') and c.get('image') and not shot['fields'].get('actors'):
                    # Only the current catalogue entry may supply a fallback image.
                    portrait = ROOT / 'characters/images' / c['image']
                    if portrait.is_file():
                        frame_parent = await asyncio.to_thread(latent.portrait_path, portrait, engine.resolution)
                if frame_parent:
                    reference = None
                    cut = False
                elif new_look or wardrobe or camera_cut:
                    # Drop scene guidance. Pack identity is bound separately.
                    reference=None
                elif world_scope:
                    # A requested move starts at the verified previous view.
                    source_scope = worldcam.scope(cid, previous) if moving_camera and not cut else world_scope
                    if control and control['op'] == 'camera' and not cut:
                        source_scope = record.get('control_source') or source_scope
                    if changing or (candidate is None and not worldcam.trusted(reference, source_scope, engine.size())):
                        reference = None
                elif (kind=='latent' and cut and anchor and not changing and not shot['reset']
                      and not new_crop and director.lens.read(shot['fields']).get('locked')):
                    # A fresh cut still needs the current crop. Use the displayed
                    # image as a reference only, never carry the old latent history.
                    reference=anchor
                elif not reframe and not reference and not c.get('ref') and c.get('image') and 'actors' not in shot['fields']:
                    reference=latent.portrait_path(ROOT/'characters/images'/c['image'])
                subject=c.get('h3_subject','person')
                delivery = ''
                if not take_seconds and not world_scope and multi and not cutscene and not silent and not shot.get('supporting_speaker') and shot.get('vocal','speech')=='speech':
                    delivery = (f"Calm measured {language.SPOKEN[shot.get('language','zh')]}, same voice and tone, precise lip sync. "
                                'Speaking continuously from the opening frame through the very end, '
                                'with even syllable spacing and natural phrasing.')
                dbg=getattr(s,'debug',{}) or {}
                # A prop has a fixed picture ordinal. Retain its cast prefix even on a
                # long take: the published frame is a separate keyframe input.
                frame_only = bool(frame_parent and not (shot['fields'].get('prop_refs') or shot['fields'].get('pose_view')))
                if reframe and engine.REF2VA:
                    frame_only = False  # Rebind the current visible pack even on a silent reset.
                if frame_only and not silent and engine.REF2VA:
                    # A validated speaker portrait and voice can accompany the published frame.
                    _, speaker = character_pack.cast_bindings(c, shot, speaking=True)
                    if speaker or (c.get('ref') and 'actors' not in shot['fields'] and character_pack.has_voice(c)):
                        frame_only = False
                # No pack is certified style-neutral. Keep the identity in the
                # shot text and omit the coupled portrait/timbre on this root.
                bind_portraits = not hidden and not frame_only and not new_look
                payload=latent.request(texts,reference,subject=subject,visual=delivery,
                    seed=s.seed if s.seed is not None else int.from_bytes(os.urandom(4),'big') % 2147483647,
                    directions=[dict(shot, director_lead=True) if take_seconds else shot],
                    character=c if bind_portraits else dict(c, ref=None),debug=dbg,defer_structure=True,
                    allow_portrait=bind_portraits,
                    continuing=bool(frame_parent or (anchor and not cut and (use_context or getattr(handoff, 'DWD', False) or not directed))))
                if not new_look and not take_seconds and cut and world_scope and not camera_cut and not wardrobe and not changing and index == 0 and kind == 'latent' and candidate is None:
                    worldcam.edit_layout(payload, cid, record['fields'], shot, anchor)
                payload['frames'] = latent.WINDOW if take_seconds else latent.window_frames(shot, silent=silent, multi=multi)
                if 'panel' in shot['fields'].get('camera', {}):
                    from . import camera_panel
                    if s.performance_mode == 'director':
                        camera_panel.archive(payload, shot, version)
                transcript_hash=latent.validate(payload,texts,[shot.get('language','zh')],
                    effects=cutscene and not silent and not any(texts))
                if frame_parent:
                    payload['first_frame'] = str(frame_parent)
                elif not take_seconds and not c.get('ref') and not world_scope and anchor and (not cut if handoff.DWD else not directed):
                    payload['first_frame']=str(anchor)
                if not payload['refs']:
                    payload.pop('refs')
                if (take_seconds or reframe) and use_context:
                    # Export the output sidecar for normal publication and archival.
                    # Never import a temporal prefix or re-anchor into a director take.
                    continuity = handoff.condition(payload, None, kind)
                elif use_context:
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
                    # Never seed a persistent anchor from a transitional view.
                    if not moving_camera:
                        handoff.plan_anchor(s,payload)
                    if not moving_camera and refresh.active(payload):
                        await asyncio.to_thread(refresh.plan, s, payload,
                            pending=pending if candidate is not None else None,
                            scope=refresh.motion_scope(cid,shot['fields']))
                    if candidate is not None and '_anchor' in payload:
                        payload['_anchor']['reference']=ref
                    if continuity!='bootstrap':reference=None
                # Preserve a same-lead starting image on an edit without importing the old
                # latent history. Explicit discontinuities and pack bindings take priority.
                if (not new_look and not changing and not camera_cut and not opening and not candidate
                        and not any(payload.get(k) for k in ('refs', 'first_frame', '_context'))
                        and not any(shot.get(k) for k in ('camera_cut', 'reset', 'teleport', 'location_jump', 'world_exit'))
                        and previous.get('world') == shot['fields'].get('world')
                        and previous.get('actors') == shot['fields'].get('actors')
                        and (set(edits).intersection(director.WARDROBE) or
                             previous.get('scene') != shot['fields'].get('scene'))):
                    parent = initial_image if not index else s.directory / f'{seq-1:04d}.tail.png'
                    if parent and await asyncio.to_thread(media.portrait_parent, parent, payload['size']):
                        payload['first_frame'] = str(parent)
                # Reference type and the visible frame budget are now final.
                h3_prompt.compose(payload, [shot], dbg)
                if bind_portraits and engine.REF2VA and 'actors' in shot['fields']:
                    expected = {}
                    character_pack.bind_cast(expected, c, shot, speaking=any(texts))
                    if ((payload.get('refs') or []) != expected['refs']
                            or payload.get('ref_audio') != expected.get('ref_audio')
                            or payload.get('_cast_refs') != expected.get('_cast_refs')
                            or (expected['refs'] and not payload['prompt'].startswith('subject_definitions:'))):
                        raise ValueError('Cast reference binding lost during conditioning')
                elif bind_portraits and c.get('ref') and not (c.get('temporary') and shot.get('reference_mode') == 'none'):
                    # Check the final conditioned request, after any parent rebinding.
                    reference = character_pack.portrait_ref(c)
                    timbre = f'pack:{cid}/voice.wav' if c['ref'].voice and any(texts) and not shot.get('supporting_speaker') else None
                    if (payload.get('refs') != [reference] or payload.get('ref_audio') != timbre
                            or not payload['prompt'].startswith('subject_definitions:')):
                        raise ValueError('Pack identity binding lost during conditioning')
                report('orientation_decision', sequence=seq, camera_reset=bool(shot.get('camera_reset')),
                       **orientation.decision(payload))
                report('speech_anchor',sequence=seq,first_frame=payload.get('first_frame'),
                       portrait=str(reference) if reference else None)
            out=stem.with_suffix('.attempt0.h3.mp4')
            await pipeline.settle(storage.run(storage.atomic_json,out.with_suffix('.request.json'),handoff.request_log(payload)))
            queued=time.perf_counter()
            await renditions.begin(s)
            async with gpu_lock:
                trace.add('app_gpu_queue',queued,time.perf_counter(),sequence=seq)
                if s.closed or s.revision!=revision or replaced():raise media.Superseded()
                if director.load(s)['version']!=version:
                    raise ValueError('其他会话已更改画面。')
                with trace.span('gpu_guard_preflight',sequence=seq):snapshot=await guard.ensure()
                report('gpu_guard',**snapshot)
                if os.getenv('H3_GPU_PERF','1')=='1':
                    gpu_samplers[seq]=GpuSampler()
                rendered=time.perf_counter()
                options={}
                if (getattr(s, 'performance_mode', None) == 'game'
                        and shot.get('mode_change', ('game',))[0] == 'game'):
                    options['game_session'] = s
                if (overlap and early_tail and index+1<len(chunks)
                        and not boundaries[index]):
                    options['early']=True
                if index==0:
                    def submitted():
                        now=time.perf_counter()
                        trace.add('first_segment_submit',now,now,sequence=seq,
                                  streaming=gate is not None and not gate.done())
                    options['on_submit']=submitted
                if serial_output():
                    single_stream.LOG.info('Serial enhancement render start sequence=%s t=%.6f',seq,time.monotonic())
                result=await renditions.render(media.render,TELA,payload,out,lambda stage,h:report('render_health',sequence=seq,stage=stage,vram_free_mb=h.get('vram_free_mb'),degraded_reason=h.get('residency',{}).get('degraded_reason'),health=h),session_id=s.id,cancelled=cancelled,**options)
                if serial_output():
                    single_stream.LOG.info('Serial enhancement render end sequence=%s t=%.6f',seq,time.monotonic())
            if post_overlap and result.get('pending_media'):
                result['_render_start']=rendered
            else:
                trace.add('tela_http_total',rendered,time.perf_counter(),sequence=seq,device='net',tela=result['job'].get('tela'))
            payload.pop('_candidate',None)
            return start,payload,result,transcript_hash,reference,directed,continuity,deferred

        def start_stage():
            nonlocal stage, work
            cache=ROOT/'handoff-cache'
            try:
                cache.mkdir(exist_ok=True)
                stage=tempfile.TemporaryDirectory(prefix='render-',dir=cache)
                work=Path(stage.name)
            except OSError as exc:
                # Still before the first submission. Never retry a render.
                s.emit('publish_serial',reason=type(exc).__name__)

        try:
            if game_job:
                await lifecycle.ensure(s)
                if cancelled():
                    continue
            if opening or control:
                if opening and not record.get('camera_reset'):
                    anchor = None
                if take and take.status == 'armed':
                    await take.boundary.wait()
                await lifecycle.ensure(s)
                if cancelled():
                    continue
            # A streaming head is private until the complete plan validates.
            # Withhold the parent now, but don't mutate the shot on rejection.
            boundary = visuals.take_boundary if take_seconds else visuals.discontinuity
            head = parts[0]['shot']
            if take_seconds:
                reason = ('opening' if opening else 'lead_recast' if changing else
                          'mode_change' if s.mode_cut_pending else visuals.take_boundary(record['fields'], head))
                fresh = bool(reason and not opening)
                trace.mark(reason or ('continuity_keep' if anchor else 'no_parent'),
                           parent=Path(anchor).name if anchor else None, version=record['version'])
            else:
                fresh = not opening and (s.mode_cut_pending or (s.turn_refresh and not head.get('camera_reset'))
                                         or boundary(record['fields'], head))
            if fresh:
                anchor = None
            if gate is not None:
                if not gate.done():
                    start_stage()
                    if stage and not serial_output() and await pipeline.reserve(s,revision):
                        # This worker owns the next sequence. Keep its files private
                        # and join/cancel the task in finally on any plan failure.
                        if take:take.admit(revision,s.sequence+1)
                        ahead=asyncio.create_task(render(0,s.sequence+1,anchor))
                parts=await asyncio.shield(gate)
                if parts is None or s.closed or s.revision!=revision:
                    continue
                if len(parts)<2 or parts[0]!=chunks[0][0]:
                    raise ValueError('First segment changed before publication')
                chunks=batches(parts,window_mode)
            continuous_audio=len(chunks)>1 and all(p['text'] or (
                p['shot'].get('cutscene') and not director.is_silent(p['shot'],p['text'])) for p in parts)
            capacity=len(chunks) if take_seconds or continuous_audio or cutscene else 2
            audio_options = {}
            if level_speech and continuous_audio:
                from . import dialogue_balance
                if dialogue_balance.eligible(parts):
                    audio_options['balance'] = dialogue_balance.Balance()
            compact=dialogue.compact_windows(parts) if not take_seconds and continuous_audio and kind=='latent' else set()
            blocked=[]
            if take_seconds:blocked.append('published_frame')
            if serial_output():
                blocked.append('experimental_serial_nr')
                post_overlap = False
            if not continuous_audio:blocked.append('continuous_audio')
            if kind!='latent':blocked.append('handoff')
            if changing:blocked.append('character')
            if os.getenv('H3_PUBLISH_OVERLAP','1')!='1':blocked.append('disabled')
            boundaries=[blocked+pipeline.shot_blocks(x[0]['shot'],y[0]['shot'],post_overlap=post_overlap)
                        for x,y in zip(chunks,chunks[1:])]+[['end']]
            decisions = [reason if take_seconds else fresh] + [
                boundary(x[0]['shot']['fields'], y[0]['shot']) for x, y in zip(chunks, chunks[1:])]
            cuts = [fresh] + [bool(decision) for decision in decisions[1:]]
            for i in range(1, len(cuts)):
                if cuts[i]:
                    boundaries[i-1].append('discontinuity')
            overlap=any(not reasons for reasons in boundaries)
            if (overlap or post_overlap) and not stage:
                start_stage()
                overlap=overlap and stage is not None
            for index,chunk in enumerate(chunks):
                if not game_job and not await pipeline.reserve(s,revision,capacity):break
                if s.mode_cut_pending and ahead is None:
                    # An already submitted window may finish. Cut before the next submission.
                    s.mode_cut_pending = False
                    cuts[index] = not opening
                    decisions[index] = 'mode_change'
                if cuts[index]:
                    current = director.load(s)
                    if current['version'] != version or s.closed or s.revision != revision:
                        raise media.Superseded()
                    trigger = decisions[index] if take_seconds else visuals.reset_reason(
                        current['fields'], chunk[0]['shot'], changing, s.turn_refresh and index == 0,
                        decisions[index] == 'mode_change')
                    style_reset = trigger == 'style_change'
                    version = visuals.clear_tail(s, current, force=style_reset, notify=not style_reset,
                                                 reason=trigger)['version']
                    anchor = None
                s.sequence+=1;seq=s.sequence;s.pipeline_outstanding.add(seq)
                if take:take.admit(revision,seq)
                stem=s.directory/f'{seq:04d}';texts=[p['text'] for p in chunk]
                shot=chunk[0]['shot']
                silent=director.is_silent(shot, texts[0])
                from . import upscale
                mode = 'off' if silent or s.performance_mode=='game' else upscale.normalize(getattr(s, 'debug', {}).get('rtx_upscale', False))
                if mode != 'off':
                    upscale.prewarm(engine.size(), mode)
                audio='none' if silent else 'generate'
                s.emit('generating',sequence=seq,text=''.join(texts),character=cid,audio=audio,tts_calls=0,
                    **({'game_target': record['game_target']} if game_job else {}),
                    segment_index=index+1,segment_count=len(chunks),
                    **({'cutscene':True} if cutscene else {}),
                    continuous_audio=continuous_audio,compact_count=len(compact),**take_info,
                    role='head' if index==0 else 'continuation',quality_policy='observe_only')
                prefetched=ahead is not None
                start,payload,result,transcript_hash,reference,directed,continuity,deferred=await (
                    ahead if prefetched else render(index,seq,anchor))
                ahead=None
                if game_job and cancelled():
                    raise media.Superseded()
                if s.closed or s.revision!=revision:break
                if preview_ended():break
                if director.load(s)['version']!=version:raise media.Superseded()
                for name,values in deferred:s.emit(name,**values)
                raw=work/stem.name
                out=raw.with_suffix('.attempt0.h3.mp4')
                final=raw.with_suffix('.mp4')
                result['window_overlap']=payload.get('window_overlap',0 if handoff.DWD else latent.OVERLAP)
                samples=result['queue_observation']['samples'];running=next((x['epoch'] for x in samples if x['status']=='in_progress'),samples[0]['epoch'])
                timeline.emit('tela_job_active',running,samples[-1]['epoch'],'gpu',session=s.id,revision=revision,sequence=seq,measurement='observed job window, includes host encode/decode; not CUDA kernel timestamps')
                s.emit('render_attempt',sequence=seq,attempt=0,audio=audio,tts_calls=0,window_count=len(texts),health_before=result['health_before'],health_after=result['health_after'],tela=result['job'].get('tela',{}))
                if s.closed or s.revision!=revision:break
                tail_path=stem.with_suffix('.tail.png')
                frames,skip=handoff.publication(payload)
                entry = 'entry_frames' in shot
                if entry:
                    frames = min(frames, shot['entry_frames'])
                reasons=list(boundaries[index])
                if s.mode_cut_pending:
                    reasons.append('mode_change')
                if not reasons:
                    if not overlap:reasons.append('staging')
                    if len(s.pipeline_outstanding)>=capacity:reasons.append('capacity')
                    if not result.get('tail_bytes'):reasons.append('missing_tail')
                s.emit('prefetch_decision',sequence=seq,capacity=capacity,
                       outstanding=len(s.pipeline_outstanding),blocked=reasons,
                       early=bool(result.get('pending_media')),post_overlap=post_overlap)
                if not reasons:
                    ref=result.get('anchor_reference',s.anchor_refs.get(payload.get('_context')))
                    ahead=asyncio.create_task(render(index+1,seq+1,tail_path,(result['tail_bytes'],ref,
                        refresh.successor(payload,tail_path,result['tail_bytes']))))
                if (idle.enabled(s) and not take_seconds and len(chunks)==1 and not cutscene and not changing and not silent
                        and not shot['reset'] and not shot['changed'] and not director.lens.directed(shot)
                        and not shot.get('edits') and not s.closed and s.revision==revision):
                    expected=dict(record,version=version+1,fields=director.lens.settled(shot['fields']),
                                  tail=tail_path.relative_to(ROOT/'runtime').as_posix())
                    idle_ahead=idle.prefetch(s,expected,'speech:'+str(seq),tail_path,
                                             payload,result,frames/24,speech=True)
                if result.get('pending_media'):
                    # Start the next inference from the verified candidate, then
                    # join the native writer. A failure cancels ahead in finally.
                    with trace.span('native_writer_wait',sequence=seq):
                        await media.finish_native_media(TELA,result,out)
                    if '_render_start' in result:
                        begin=result.pop('_render_start')
                        end=time.perf_counter()
                        trace.add('tela_http_total',begin,end,sequence=seq,device='net',tela=result['job'].get('tela'))
                        # Same HTTP-through-download envelope as a completed job.
                        result['http_wall_s']=end-begin-result.get('timing',{}).get('request_prepare_s',0)
                    if s.closed or s.revision!=revision:break
                post=None if s.performance_mode=='game' else postprocess.paths(payload,tail_path)
                private=post_overlap and stage is not None
                extra=[]
                if private:
                    # Never expose speculative state in the session or the
                    # mounted media directory. Only the owner promotes it.
                    ctx=handoff.context_path(tail_path,kind)
                    staged=work/'context'/ctx.name
                    if post:
                        post=(post[0],staged.with_suffix('.soft.npz'))
                    extra.append(pipeline.cpu(trace,'handoff_save',handoff.save,
                        tail_path,kind,out,result,payload['size'],raw.with_suffix('.tail.handoff'),
                        worldcam.scope(cid,shot['fields']),staged,sequence=seq))
                elif stage:
                    uncommitted=tail_path
                image=raw.with_suffix('.tail.png')
                reuse=not take_seconds and bool(post) and os.getenv('H3_REUSE_TAIL','1')=='1'
                if reuse:
                    post=postprocess.with_tail(post,image)
                elif not take_seconds:
                    extra.append(pipeline.cpu(trace,'anchor_decode',idle.tail,out,image,sequence=seq))
                completed=await pipeline.settle(
                    pipeline.publish(s,trace,seq,revision,out,final,target=frames,skip=skip,silent=silent,entry=entry,
                                     post=post,crf=payload['crf'],encode_quality=payload.get('encode_quality'),
                                     **audio_options),*extra)
                prepared=completed[0]
                if prepared is None or s.closed or s.revision!=revision:break
                if reuse:
                    timing=prepared.get('postprocess',{}).get('raw_tail_ms')
                    if timing is None or not image.is_file():
                        await pipeline.settle(pipeline.cpu(trace,'anchor_decode',idle.tail,out,image,sequence=seq))
                    else:
                        trace.mark('raw_tail_saved',sequence=seq,elapsed_ms=timing)
                scaling = dict(upscale_mode=mode, upscaled=False, upscale_ms=0, output_size=payload.get('size'))
                if mode != 'off':
                    scaling.update((await pipeline.settle(pipeline.cpu(
                        trace, 'upscale', upscale.apply, final, frames, mode, sequence=seq)))[0])
                    if s.closed or s.revision!=revision:break
                    if 'upscale_error' in scaling:
                        s.emit('upscale_fallback', sequence=seq, revision=revision, **scaling)
                        scaling.pop('upscale_error')
                        scaling['upscale_fallback'] = True
                if take_seconds:
                    # Sample the last published frame after trimming, color correction
                    # and any scaling. A failed tail read aborts before commit.
                    await pipeline.settle(pipeline.cpu(trace,'published_tail',idle.tail,final,image,sequence=seq))
                sampler=gpu_samplers.get(seq)
                if sampler:
                    sampler.stop.set()  # overlap the final reading with handoff I/O
                if use_context and not private:
                    marker=raw.with_suffix('.tail.handoff')
                    await pipeline.settle(storage.run(handoff.save,tail_path,kind,out,result,payload['size'],marker,worldcam.scope(cid,shot['fields'])))
                if sampler:
                    gpu_perf=await sampler.finish()
                    del gpu_samplers[seq]
                    trace.mark('gpu_perf',sequence=seq,**gpu_perf)
                if s.closed or s.revision!=revision:break
                if preview_ended():break
                if replaced() or director.load(s)['version']!=version:raise media.Superseded()
                if s.pipeline_error:raise s.pipeline_error
                if stage:
                    # No await from promotion through version commit.
                    if private:
                        ctx.parent.mkdir(parents=True,exist_ok=True)
                        if (ctx.exists() or ctx.with_suffix('.soft.npz').exists()
                                or any((s.directory/f.name).exists() for f in work.glob(stem.name+'.*'))):
                            raise FileExistsError('Refusing to replace an existing segment')
                        promoted.append(staged.rename(ctx))
                        soft=staged.with_suffix('.soft.npz')
                        if soft.exists():
                            promoted.append(soft.rename(ctx.with_suffix('.soft.npz')))
                    for file in work.glob(stem.name+'.*'):
                        promoted.append(file.rename(s.directory/file.name))
                    out=s.directory/out.name
                    final=s.directory/final.name
                # A preview cannot become the parent, seed or visual state of
                # the first directed shot. The recording still has a fresh root.
                saved=record if preview else director.commit(s,version,cid,shot['fields'],tail_path,record.get('guest'))
                uncommitted=None
                promoted.clear()
                if not preview and not game_job:
                    performance.publish(s,shot)
                if use_context and not take_seconds and not preview:
                    if not director.lens.moving(shot['fields']):
                        handoff.remember_anchor(s,payload,tail_path,result)
                    refresh.commit(s,payload,tail_path,seq,result['job'].get('id'))
                if changing:
                    s.lineage_start = time.monotonic()
                    previous=s.cid
                    s.cid=cid
                    s.role_name=c['prompt_name']
                    s.history.clear()
                    s.anchor_refs.clear()
                    s.emit('role_changed',previous=previous,character=cid)
                    s.apply_language(record['pending_language'])
                    changing=False
                version=saved['version']
                if not preview:
                    s.idle_anchor=str(tail_path)
                    s.anchor_version=version
                ready=stamp()
                delta = language.published_delta(shot, texts, published)
                published.append(delta)
                # The role-change branch above is the context boundary.
                if not (opening or control) or shot.get('acknowledgement'):s.emit('reply_delta',text=delta)
                event=dict(sequence=seq,character=cid,role_name=c['prompt_name'],text=''.join(texts),texts=texts,revision=revision,
                    cast=director.cast.public(saved),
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
                if game_job:
                    event['game_target'] = record['game_target']
                    event['game_time_s'] = record.get('game_time_s', 0.0)
                    if record.get('game_continuation'):
                        event['game_continuation'] = True
                    # Coalesce plans in the mailbox, never published media.
                    # Preserve both successors for ordered snapshot recovery
                    # even if a previous played receipt was lost.
                    from .playback_clock import SUCCESSORS
                    while len(s.pending) >= SUCCESSORS:
                        old = next(iter(s.pending))
                        s.pending.pop(old)
                        s.pipeline_outstanding.discard(old)
                if 'game_accel' in result:
                    event['game_accel'] = result['game_accel']
                if 'dialogue_balance' in prepared:
                    event['dialogue_balance'] = prepared['dialogue_balance']
                if handoff.DWD:
                    event.update(dwd=True,window_mode='single_pass',video_vae_decode_passes_per_attempt=0,
                                 decoded_frame_feedback_encodes=int('first_frame' in payload))
                if shot.get('supporting_speaker'):
                    event['supporting_speaker']=shot['supporting_speaker']
                if shot['fields'].get('world'):
                    event['world_shot']=True
                elif director.staged(shot['fields'],cid) and kind=='latent':
                    event['scene_shot']=True
                elif idle.dialogue_idle(shot):
                    event['dialogue_idle']=True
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
                if take_seconds:
                    event.update(take_info, decoded_frame_feedback_encodes=int('first_frame' in payload),
                                 continuity_reason=decisions[index] or ('continuity_keep' if payload.get('first_frame') else 'no_parent'))
                    if payload.get('first_frame'):
                        event.update(handoff_input='first_frame', continuity='first_frame',
                                     cross_chunk_continuity='first_frame')
                if 'crf' in prepared:event['crf']=prepared['crf']
                if 'postprocess' in prepared:event['postprocess']=prepared['postprocess']
                if 'subtitle_repair' in prepared:
                    event['subtitle_repair']=prepared['subtitle_repair']
                    event['pixel_composite']=bool(prepared['subtitle_repair'].get('frames'))
                trace.mark('segment_ready',sequence=seq)
                event['profile']=trace.export()
                event['perf']=segment_perf(event)
                event['perf'].update(scaling)
                if private:
                    event['perf']['post_overlap']=True
                record_history(event,cid)
                # Preserve the actual random draw separately from the caller's seed override.
                if preview:
                    event['director_preview'] = True
                else:
                    s.last_segment_seed = (payload or {}).get('seed')
                if take_seconds:
                    from . import director_review
                    director_review.publish(s,event,s.last_segment_seed)
                s.pending[seq]=event;s.emit('segment',**event)
                if s.performance_mode != 'game' and not await renditions.require(s, event, cancelled):
                    raise RuntimeError('Experimental serial enhancement paused: enhancement failed; retry playback or disable enhancement.')
                renditions.end()
                if game_job:
                    performance.publish(s, shot)
                elif s.performance_mode == 'game':
                    # A world entry or a manual mode opening can be published
                    # by the legacy owner. Its committed tail starts game time.
                    game_turn.get(s).start(parent_sequence=seq)
                if control:
                    s.emit('control_rendered', sequence=seq, **control)
                if shot.get('camera_reset') and payload.get('first_frame') == str(anchor):
                    s.emit('camera_reframed', trigger='camera_reset')
                if event.get('replaces_revision') is not None and event['final_segment']:
                    s.emit('retake_ready', trigger='retake')
                if take:take.publish(event,final,tail_path,payload,entry,c)
                await storage.run(storage.atomic_json,stem.with_suffix('.profile.json'),event['profile'])
                task=asyncio.create_task(record_diagnostics(s,trace,stem,final if skip or entry else out,texts,prepared,result,seq,revision));s.diagnostic_tasks.add(task);task.add_done_callback(s.diagnostic_tasks.discard)
                anchor=tail_path
            if published and s.revision==revision and (opening or control):
                s.history_version=version
            elif published and s.revision==revision and not record.get('game_continuation'):
                prior = s.history[:-2] if event.get('replaces_revision') else s.history
                s.history=(prior+[{'role':'user','content':s.last_user},
                                      {'role':'assistant','content':''.join(published)}])[-12:]
                s.history_version=version
        except media.Superseded:
            if game_job and s.game_turns is turns:
                game_turn.stop(s, 'render_superseded')
            if not s.closed and s.revision==revision:
                s.emit('error',stage='superseded',message='另一会话已更新画面。')
        except pipeline.EmptyAudio as e:
            if game_job and s.game_turns is turns:
                game_turn.stop(s, 'audio_empty')
            if not s.closed and s.revision==revision:s.emit('error',stage='audio_empty',revision=revision,message=str(e),automatic_retry=False)
        except Exception as e:
            if game_job and s.game_turns is turns:
                game_turn.stop(s, 'engine_failure')
            if not s.closed and s.revision==revision:
                detail=str(e).strip() or f'本段生成中断（{type(e).__name__}），请确认引擎状态后重试。'
                s.emit('error',stage='native_render',revision=revision,message=detail,
                       error_type=type(e).__name__,automatic_retry=False)
        finally:
            renditions.end()
            if take:take.end_work(revision)
            if ahead is not None:
                ahead.cancel()
                await asyncio.gather(ahead,return_exceptions=True)
            from .playback_clock import ledger
            clock=ledger(s)
            if clock.revision == revision:
                for key in list(clock.reservations):
                    if key.startswith('segment:'):
                        clock.release(key)
            for sampler in gpu_samplers.values():
                await sampler.close()
            if stage:
                if uncommitted:
                    ctx=handoff.context_path(uncommitted,'latent')
                    for path in [ctx,ctx.with_suffix('.soft.npz')]:
                        path.unlink(missing_ok=True)
                for path in promoted:
                    path.unlink(missing_ok=True)
                stage.cleanup()
            if s.revision==revision:
                for seq in list(s.pipeline_outstanding):
                    if seq not in s.pending:s.pipeline_outstanding.discard(seq)
            try:
                if idle_ahead:
                    if published and not idle_ahead.stale():
                        idle_ahead.adopt(event['duration'])
                    else:
                        await idle_ahead.discard()
                elif not game_job and idle.enabled(s) and published and not s.closed and s.revision==revision and event['final_segment']:
                    idle.after_speech(s,event)
            finally:
                if s.revision == revision:
                    s.game_end = None
                s.entering_world = None
                s.pipeline_signal.set();s.active_render=False
