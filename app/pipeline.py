"""Bounded rendered/publishing/playing slots and CPU publication tasks."""
import asyncio,time
class EmptyAudio(ValueError):pass

async def reserve(s,revision,capacity=2):
    if getattr(s,'pipeline_error',None):raise s.pipeline_error
    while len(s.pipeline_outstanding)>=capacity:
        s.pipeline_signal.clear()
        if s.closed or s.revision!=revision:return False
        try:await asyncio.wait_for(s.pipeline_signal.wait(),.2)
        except asyncio.TimeoutError:pass
        if getattr(s,'pipeline_error',None):raise s.pipeline_error
    return not s.closed and s.revision==revision

async def cpu(trace,stage,fn,*args,**meta):
    def run():
        begin=time.perf_counter()
        try:return fn(*args)
        finally:trace.add(stage,begin,time.perf_counter(),device='cpu',**meta)
    return await asyncio.to_thread(run)

async def publish(s,trace,seq,revision,out,final,predecessor=None,*,target=None,plate=None,silent=False,skip=0,post=None,crf=None,entry=False):
    from . import media,native_asr
    async def audio():
        if silent:return {'audio_onset_s':None}
        with trace.span('audio_presence_check',device='cpu',sequence=seq):return await native_asr.read_audio(final if skip or entry else out)
    from functools import partial
    encode=partial(media.publish_video,out,final,target if entry or skip or target==100 else None,plate=plate,skip=skip)
    if entry:encode=partial(encode,entry=True)
    if crf is not None:encode=partial(encode,crf=crf)
    if post:encode=partial(encode,post=post)
    publication_task=cpu(trace,'publish_transcode',encode,sequence=seq)
    if skip or entry:
        # ASR, energy onset and the player must all see the same timeline.
        publication=await publication_task
        prepared=await audio()
    else:
        prepared,publication=await settle(audio(),publication_task)
    if entry or target==100:prepared['native_frames']=publication['native_frames']
    if 'crf' in publication:prepared['crf']=publication['crf']
    if 'postprocess' in publication:prepared['postprocess']=publication['postprocess']
    if 'subtitle_repair' in publication:
        prepared['subtitle_repair']=publication['subtitle_repair']
    if predecessor:await predecessor
    if s.closed or s.revision!=revision:return None
    if not silent and prepared['audio_empty']:raise EmptyAudio('这段没有声音，请再说一次。')
    return prepared


async def settle(*operations):
    """Join file writers on error and cancellation, including to_thread work."""
    group = asyncio.gather(*operations, return_exceptions=True)
    try:
        values = await asyncio.shield(group)
    except asyncio.CancelledError:
        await group
        raise
    for value in values:
        if isinstance(value, BaseException):
            raise value
    return values


def shot_blocks(current, following, *, post_overlap=False):
    """Names only, so scheduling telemetry never copies prompts or dialogue."""
    vocal = current.get('vocal', 'speech')
    reasons = []
    if vocal != following.get('vocal', 'speech'):
        reasons.append('vocal')
    if following['fields'] != current['fields']:
        reasons.append('fields')
    if following['fields'].get('active_action_silent'):
        reasons.append('active_action_silent')
    if current.get('language', 'zh') != following.get('language', 'zh'):
        reasons.append('language')
    if following.get('conflicts_active'):
        reasons.append('conflict')
    # World missions describe a new movement in each window. director.plan
    # normalizes the rig. Check that the planned cue already matches it.
    # A cue is local to the child. Never copy it from the previous window.
    fields = following['fields']
    if (vocal == 'speech' and fields.get('world') and fields.get('camera_mode')
            and current.get('cutscene') and following.get('cutscene')
            and following['action_mode'] == 'once' and following.get('action')):
        from . import worldcam
        camera = following.get('camera', '')
        if camera == worldcam.movement(fields, camera):
            reasons.extend(k for k in ('edits','changed','reset') if following.get(k))
            return reasons
    # A one-window gesture in ordinary dialogue changes the child's prompt
    # only. Keep all checks on cast/set, cuts, camera and audio boundaries.
    gesture = (post_overlap and vocal == 'speech' and not fields.get('world')
               and not following.get('cutscene') and not current.get('cutscene')
               and following['action_mode'] == 'once' and following.get('action'))
    if not gesture and following['action_mode'] != 'keep':
        reasons.append('action_mode')
    reasons.extend(k for k in ('camera','action','edits','changed','reset')
                   if following.get(k) and not (gesture and k == 'action'))
    if vocal != 'speech':
        from .latent import SONGS
        if (vocal not in SONGS
                or current.get('action_mode') != 'keep'
                or any(current.get(k) for k in ('camera','action','edits','changed','reset'))
                or any(shot.get(k) for shot in (current, following)
                       for k in ('cutscene','entry_frames','sound','conflicts_active'))):
            reasons.append('song_boundary')
    return reasons


def same_shot(current, following):
    return not shot_blocks(current, following)
