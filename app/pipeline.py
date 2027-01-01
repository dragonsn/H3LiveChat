"""Bounded rendered/publishing/playing slots and CPU publication tasks."""
import asyncio,time
from . import camera as lens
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

async def publish(s,trace,seq,revision,out,final,predecessor=None,*,target=None,plate=None,silent=False,skip=0,
                  post=None,crf=None,entry=False,encode_quality=None,balance=None):
    from . import media,native_asr
    async def audio():
        if silent:return {'audio_onset_s':None}
        with trace.span('audio_presence_check',device='cpu',sequence=seq):return await native_asr.read_audio(final if skip or entry else out)
    from functools import partial
    encode=partial(media.publish_video,out,final,target if entry or skip or target==100 else None,plate=plate,skip=skip)
    if (getattr(s, 'performance_mode', None) in ('game', 'dialogue')
            and getattr(s, 'live_kbps', None) and not getattr(s, 'recording', None)
            and (s.performance_mode == 'game' or not getattr(s, 'single_enabled', False))):
        encode=partial(encode,live_kbps=s.live_kbps)
    if getattr(s, 'performance_mode', None) == 'game':
        encode=partial(encode,enhance=False)
        post=None
    if entry:encode=partial(encode,entry=True)
    if crf is not None:encode=partial(encode,crf=crf)
    if encode_quality:encode=partial(encode,encode_quality=encode_quality)
    if balance is not None:encode=partial(encode,balance=balance)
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
    if 'publish_wait_ms' in publication:
        trace.mark('publication',sequence=seq,wait_ms=publication['publish_wait_ms'],
                   maxrate=publication.get('delivery_maxrate'))
    if 'postprocess' in publication:prepared['postprocess']=publication['postprocess']
    if 'dialogue_balance' in publication:prepared['dialogue_balance']=publication['dialogue_balance']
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
    fields = following['fields']
    if lens.directed(following):
        reasons.append('camera')
    if (vocal == 'speech' and fields.get('world')
            and current.get('cutscene') and following.get('cutscene')
            and following['action_mode'] == 'once' and following.get('action')):
        reasons.extend(k for k in ('edits','changed','reset') if following.get(k))
        return reasons
    # A one-window gesture in ordinary dialogue changes the child's prompt
    # only. Keep all checks on cast/set, cuts, camera and audio boundaries.
    gesture = (post_overlap and vocal == 'speech' and not fields.get('world')
               and not following.get('cutscene') and not current.get('cutscene')
               and following['action_mode'] == 'once' and following.get('action'))
    if not gesture and following['action_mode'] != 'keep':
        reasons.append('action_mode')
    reasons.extend(k for k in ('action','edits','changed','reset')
                   if following.get(k) and not (gesture and k == 'action'))
    if vocal != 'speech':
        from .latent import SONGS
        if (vocal not in SONGS
                or current.get('action_mode') != 'keep'
                or lens.directed(current) or any(current.get(k) for k in ('action','edits','changed','reset'))
                or any(shot.get(k) for shot in (current, following)
                       for k in ('cutscene','entry_frames','sound','conflicts_active'))):
            reasons.append('song_boundary')
    return reasons


def same_shot(current, following):
    return not shot_blocks(current, following)
