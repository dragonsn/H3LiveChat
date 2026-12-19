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


def same_shot(current, following):
    vocal = current.get('vocal', 'speech')
    if (vocal != following.get('vocal', 'speech')
            or following['fields'] != current['fields']
            or following['fields'].get('active_action_silent')
            or following['action_mode'] != 'keep'
            or any(following.get(k) for k in ('camera','action','edits','changed','reset'))):
        return False
    if vocal == 'speech':
        return True
    # Only steady lyric continuations. Persistent action, world and camera
    # are already compared in fields. Never carry a one-shot cue forward.
    from .latent import SONGS
    return (vocal in SONGS
            and current.get('language', 'zh') == following.get('language', 'zh')
            and current.get('action_mode') == 'keep'
            and not any(current.get(k) for k in ('camera','action','edits','changed','reset'))
            and not any(shot.get(k) for shot in (current, following)
                        for k in ('cutscene','entry_frames','sound','conflicts_active')))
