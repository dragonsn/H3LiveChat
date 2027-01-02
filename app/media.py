"""Media preparation and measurable continuity gates; no GPU allocations here."""
import asyncio
import base64
from functools import cache
import json
import logging
import os
import re
import subprocess
import threading
import time
import wave
from pathlib import Path

import cv2
import httpx
import numpy as np
from . import storage
from .orientation import orient_prompt

cv2.setNumThreads(2)
FPS = 24

async def command(args):
    p = await asyncio.create_subprocess_exec(*map(str,args),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    out,err=await p.communicate()
    if p.returncode:raise RuntimeError(err.decode(errors='replace')[-1800:])
    return out

def frames_from(path):
    cap=cv2.VideoCapture(str(path));frames=[]
    while True:
        ok,frame=cap.read()
        if not ok:break
        frames.append(frame)
    cap.release()
    if not frames:raise ValueError('No video frames: '+str(path))
    return np.stack(frames)

def mae(a,b):
    return float(np.abs(a.astype(np.float32)-b.astype(np.float32)).mean()/255)

def read_image(path):
    # OpenCV's Windows image file APIs may use the system ANSI code page.
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None


def write_png(path, frame):
    ok, data = cv2.imencode('.png', frame)
    if not ok:
        raise OSError('PNG encoding failed')
    storage.atomic_bytes(path, data.tobytes())


def image_at(path,w,h):
    a=cv2.imread(str(path))
    if a is None:raise ValueError('Cannot read image: '+str(path))
    return cv2.resize(a,(w,h),interpolation=cv2.INTER_AREA)

def gray(a):return cv2.cvtColor(a,cv2.COLOR_BGR2GRAY).astype(np.float32)/255

def audio_metrics(path):
    with wave.open(str(path),'rb') as w:
        sr=w.getframerate();channels=w.getnchannels();samples=w.getnframes()
        values=np.frombuffer(w.readframes(samples),np.int16).reshape(-1,channels).astype(np.float32)/32768
    block=max(1,sr//100);mono=np.max(np.abs(values),axis=1)
    hits=np.where(mono>.01)[0]
    return {'audio_duration_s':samples/sr,'audio_onset_s':float(hits[0]/sr) if len(hits) else None,
            'audio_end_s':float(hits[-1]/sr) if len(hits) else None,'peak':float(mono.max(initial=0))}

def boundary(a,b):
    ga,gb=gray(a),gray(b)
    shift,response=cv2.phaseCorrelate(ga,gb)
    return {'mae':mae(a,b),'luma_delta':float(abs(ga.mean()-gb.mean())),
            'channel_delta':np.abs(a.mean(axis=(0,1))-b.mean(axis=(0,1))).tolist(),
            'translation_px':float(np.hypot(*shift)),'phase_response':float(response)}

def inspect(frames):
    small=[cv2.resize(f,(128,80)) for f in frames]
    differences=np.array([sum(cv2.mean(cv2.absdiff(a,b))[:3])/(3*255) for a,b in zip(small,small[1:])],dtype=np.float32)
    longest=current=0
    for d in differences:
        current=current+1 if d<0.0004 else 0
        longest=max(longest,current)
    return {'frame_diff_peak':float(differences.max(initial=0)),
            'frame_diff_median':float(np.median(differences)),
            'max_near_static_s':(longest+1)/FPS,
            'frame_differences':differences.tolist()}

def face_region(anchor):
    h,w=anchor.shape[:2]
    # OpenCV 5 omits legacy Haar; our built-in portraits use a central face crop.
    if not hasattr(cv2,'CascadeClassifier'):return w//4,h//8,3*w//4,7*h//8
    detector=cv2.CascadeClassifier(cv2.data.haarcascades+'haarcascade_frontalface_default.xml')
    faces=detector.detectMultiScale(cv2.cvtColor(anchor,cv2.COLOR_BGR2GRAY),1.1,4,minSize=(24,24))
    if len(faces):
        x,y,fw,fh=max(faces,key=lambda b:b[2]*b[3]);pad=int(fw*.15)
        return max(0,x-pad),max(0,y-pad),min(w,x+fw+pad),min(h,y+fh+pad)
    return w//4,h//8,3*w//4,7*h//8

def prepare(raw,first,anchor,dest,kind='speech',audio=None):
    """Reject gross jumps BEFORE endpoint blending; normalize WB, then ease endpoints.

    The raw and delivered metrics are both retained. Thresholds are engineering
    guards, not a claim that MAE proves perceptual identity or lip-sync.
    """
    prepare_start=time.perf_counter()
    frames=frames_from(raw);n,h,w,_=frames.shape
    start=image_at(first,w,h);end=frames[-1].copy() if kind=='action' else image_at(anchor,w,h)
    before={'entry':boundary(start,frames[0]),'exit':boundary(frames[-1],end),**inspect(frames)}
    x1,y1,x2,y2=face_region(start)
    face=frames[:,y1:y2,x1:x2];face_stats=inspect(face)
    before['face_region']=[int(x1),int(y1),int(x2),int(y2)]
    before['face_entry_mae']=mae(start[y1:y2,x1:x2],face[0])
    before['face_exit_mae']=mae(end[y1:y2,x1:x2],face[-1])
    before['face_frame_diff_peak']=face_stats['frame_diff_peak']
    anchor_hsv=cv2.cvtColor(start,cv2.COLOR_BGR2HSV)
    histogram=np.bincount((anchor_hsv[:,:,0][anchor_hsv[:,:,1]>100]//10).flatten(),minlength=18)
    present=np.where(histogram>h*w*.002)[0]
    allowed=np.unique(np.concatenate([(present+i)%18 for i in (-1,0,1)]))
    hue_allowed=np.zeros(18,dtype=bool);hue_allowed[allowed]=True
    novelty=[]
    for f in frames:
        hsv=cv2.cvtColor(f,cv2.COLOR_BGR2HSV)
        novelty.append(float(((hsv[:,:,1]>180)&~hue_allowed[hsv[:,:,0]//10]).mean()))
    before['novel_saturated_area_peak']=max(novelty)
    # A forced keyframe should already be close; large mismatches are regenerated.
    reasons=[]
    if min(w,h)<320 or max(w,h)<512:reasons.append('below face floor (short side 320, long side 512)')
    if before['entry']['mae']>.115:reasons.append('entry appearance mismatch')
    if before['exit']['mae']>.115:reasons.append('exit appearance mismatch')
    if before['frame_diff_peak']>.15:reasons.append('internal cut / abrupt pose change')
    if max(before['face_entry_mae'],before['face_exit_mae'])>.14:reasons.append('face pose / identity endpoint mismatch')
    if before['face_frame_diff_peak']>.18:reasons.append('abrupt face motion')
    if before['novel_saturated_area_peak']>.008:reasons.append('unrequested colored light / overlay artifact')
    for edge in ('entry','exit'):
        b=before[edge]
        if b['phase_response']>.25 and b['translation_px']>max(w,h)*.035:
            reasons.append(edge+' framing shift')
    if before['max_near_static_s']>=2:reasons.append('static interval >= 2 seconds')
    report={'raw':before,'reasons':reasons,'accepted':not reasons,'thresholds':{
        'endpoint_mae':.115,'frame_diff_peak':.15,'framing_fraction':.035,'static_s':2}}
    if reasons:return report
    # Use the border (mostly background) to remove exposure / WB pumping.
    mask=np.zeros((h,w),bool);mask[:max(2,h//12)]=True;mask[-max(2,h//12):]=True
    mask[:,:max(2,w//12)]=True;mask[:,-max(2,w//12):]=True
    mask8=mask.astype(np.uint8)
    target=np.array(cv2.mean(start,mask8)[:3]);gain=np.ones(3,np.float32)
    adjusted=[]
    for i,f in enumerate(frames):
        current=np.array(cv2.mean(f,mask8)[:3])
        desired=np.clip((target+8)/(current+8),.90,1.10)
        gain=.8*gain+.2*desired
        lut=np.clip(np.arange(256)[:,None]*gain[None,:],0,255).astype(np.uint8).reshape(256,1,3)
        adjusted.append(cv2.LUT(f,lut))
    frames=np.stack(adjusted)
    overlap=8
    for i in range(overlap):
        t=i/(overlap-1);weight=t*t*(3-2*t)
        frames[i]=cv2.addWeighted(start,1-weight,frames[i],weight,0)
        frames[-1-i]=cv2.addWeighted(end,1-weight,frames[-1-i],weight,0)
    # First/last pixels are actual anchors; transitions remain moving between them.
    report['delivered']={'entry':boundary(start,frames[0]),'exit':boundary(frames[-1],end),**inspect(frames)}
    report['transition_frames']=overlap
    report['delivered']['boundary_window_peak']=max(
        report['delivered']['frame_differences'][:overlap*2]+
        report['delivered']['frame_differences'][-overlap*2:])
    face_edges=[inspect(frames[:overlap*2+1,y1:y2,x1:x2]),inspect(frames[-overlap*2-1:,y1:y2,x1:x2])]
    report['delivered']['face_boundary_peak']=max(x['frame_diff_peak'] for x in face_edges)
    if report['delivered']['boundary_window_peak']>.055:
        report['accepted']=False;report['reasons'].append('post-correction boundary motion too large')
        return report
    if report['delivered']['face_boundary_peak']>.09:
        report['accepted']=False;report['reasons'].append('post-correction face motion too large')
        return report
    # No hidden fake audio: mux the exact input PCM later in finish_video.
    transcode_start=time.perf_counter();report['qc_compute_s']=transcode_start-prepare_start
    args=['ffmpeg','-hide_banner','-loglevel','error','-y','-f','rawvideo',
        '-pix_fmt','bgr24','-s',f'{w}x{h}','-r',str(FPS),'-i','pipe:0']
    if audio:args+=['-i',str(audio),'-map','0:v:0','-map','1:a:0','-c:a','aac','-b:a','128k','-ar','44100','-ac','2','-t',str(n/FPS)]
    else:args+=['-an']
    args += [
        '-c:v','libx264','-threads','2','-preset','veryfast','-crf','18','-pix_fmt','yuv420p',
        '-profile:v','baseline','-level:v','3.0','-movflags','+faststart',str(dest)]
    proc=subprocess.Popen(args,
        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    _,err=proc.communicate(frames.tobytes())
    if proc.returncode:raise RuntimeError(err.decode(errors='replace'))
    report['video_transcode_s']=time.perf_counter()-transcode_start
    report['mux_mode']='combined' if audio else 'separate'
    cv2.imwrite(str(dest.with_suffix('.tail.png')),frames[-1])
    cv2.imwrite(str(dest.with_suffix('.head.png')),frames[0])
    report['frames']=n;report['duration']=n/FPS
    return report

class Superseded(Exception):pass

class RefModUnavailable(Exception):
    """Definitive rejection before enqueue or a terminal reference failure."""


async def render(tela,payload,out,on_health=None,cancelled=None,timeout_s=100,priority='dialogue',session_id=None,*,early=False,on_submit=None,offline=None,game_session=None):
    prompt=payload['prompt']
    if re.search(r'subtitle|quoted',prompt,re.I):
        raise ValueError('Invalid video prompt')
    try:
        async with asyncio.timeout(timeout_s):
            try:
                return await _render(tela,payload,out,on_health,cancelled,priority=priority,session_id=session_id,early=early,on_submit=on_submit,offline=offline,game_session=game_session)
            except RefModUnavailable:
                logging.getLogger(__name__).warning('Tela rejected RefMod, retrying with validated raw references')
                return await _render(tela,payload,out,on_health,cancelled,priority=priority,session_id=session_id,early=early,on_submit=on_submit,offline=offline,allow_refmod=False,game_session=game_session)
    except TimeoutError as e:
        if offline:raise TimeoutError('Offline Tela timed out') from e
        raise TimeoutError('Tela 请求超过 100 秒，已放弃等待；可以重说或直接发送下一句。') from e

def portrait_parent(path, size):
    """Only use an existing portrait image for a portrait edit. No content detection."""
    w, h = map(int, size.split('x'))
    if w >= h:
        return False
    image = read_image(path)
    return image is not None and image.shape[0] > image.shape[1]


def portrait_input(value):
    """Fit a validated image to a 9:16 input canvas without rotating or losing subject edges."""
    binary = isinstance(value, bytes)
    if not binary and not value.startswith('data:image/'):
        return value
    raw = value if binary else base64.b64decode(value.partition(',')[2])
    if not raw or (raw.startswith(b'RIFF') and raw[8:12] == b'WAVE'):
        return value
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return value
    height, width = image.shape[:2]
    if width * 16 == height * 9:
        return value
    # Fit the entire reference, including off-centre cast members and props. A landscape
    # source must not create a giant canvas. Bound new rasters to 1152x2048 and
    # replicate edges instead of adding black bars. Original files remain untouched.
    unit = min(128, (max(width, height) + 15) // 16)
    w, h = 9 * unit, 16 * unit
    scale = min(1., w / width, h / height)
    if scale < 1:
        width, height = max(1, round(width * scale)), max(1, round(height * scale))
        image = cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)
    x, y = (w - width) // 2, (h - height) // 2
    image = cv2.copyMakeBorder(image, y, h-height-y, x, w-width-x, cv2.BORDER_REPLICATE)
    data = cv2.imencode('.png', image, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1].tobytes()
    return data if binary else 'data:image/png;base64,' + base64.b64encode(data).decode()


def portrait_inputs(wire):
    """Only image slots change. Keep audio, video and latent handoffs intact."""
    width, height = map(int, wire['size'].split('x'))
    if width >= height:
        return
    if wire.get('refs'):
        wire['refs'] = [portrait_input(ref) for ref in wire['refs']]
    first = wire.get('first_frame')
    if first:
        wire['first_frame'] = portrait_input(first)
    if last := wire.get('last_frame'):
        wire['last_frame'] = wire['first_frame'] if last == first else portrait_input(last)


def prepare_wire(payload, *, allow_refmod=True, offline=None, binary_photo=False, binary_pack=False):
    from . import character_pack, engine, h3_prompt, handoff, refmod
    pack = character_pack.check_references(payload)
    cast_refs = pack if isinstance(pack, character_pack.CastReferences) else None
    if cast_refs:
        pack = None
    if pack is not None and not isinstance(pack, character_pack.References):
        raise ValueError('Resolve the character references before rendering')
    wire=dict(payload, **offline.spark) if offline else engine.resolve_spark(dict(payload))
    wire.pop('encode_quality', None)  # Live publication only, never a Tela option.
    wire.pop('_orientation_terms', None)
    scenes = wire.pop('_portrait_scenes', ())
    wire.pop('_camera_control', None)  # Local request archive only.
    # The pack switch only affects validated regular pairs. Silent requests
    # and explicit portrait-only shots must still omit the WAV.
    if payload.get('_prop_refs') or payload.get('_pose_view'):
        allow_refmod = binary_pack = binary_photo = False
    photo = bool(pack and not pack.extra_images and not pack.stack and (binary_pack if pack.voice else binary_photo) and not offline
                 and not any(wire.get(k) for k in ('first_frame','last_frame','audio_file'))
                 and wire.get('_handoff','latent') == 'latent'
                 and all(type(v) in (str,int,float) for k,v in wire.items()
                         if not k.startswith('_') and k != 'refs'))
    if wire.get('size'):
        wire['prompt']=orient_prompt(wire['prompt'],wire['size'],scenes=scenes)
    if cast_refs:
        wire.pop('_cast_refs')
        wire.pop('ref_audio', None)
        wire['refs'] = [p.portrait_uri for p in cast_refs.portraits]
        if cast_refs.voice:
            wire['refs'].append(cast_refs.voice.voice_uri)
    elif pack:
        module = refmod.select(payload, pack) if allow_refmod and pack.refmod_available else None
        voice = wire.pop('ref_audio', None)
        prompt = h3_prompt.module_prompt(wire['prompt'], pack) if module else None
        if prompt is not None:
            wire['prompt'] = prompt
            photo = False
            wire['refmod'] = module
            # A v4 visual stack has no audio member. Keep the independently validated timbre.
            if pack.stack and voice:
                wire['refs'] = [pack.voice_uri]
            else:
                del wire['refs']
        else:
            wire['refs'] = [pack.portrait if photo else pack.portrait_uri]
            if voice:
                wire['refs'].append(pack.voice if photo else pack.voice_uri)
    elif wire.get('refs'):
        wire['refs']=[('data:image/png;base64,'+base64.b64encode(Path(ref).read_bytes()).decode()) if not ref.startswith(('data:','http:','https:')) else ref for ref in wire['refs']]
    if '_prop_refs' in wire:
        from . import prop_assets
        prop_assets.append_wire(wire)
    if '_pose_view' in wire:
        from . import pose_view
        pose_view.append_wire(wire)
    # A photo loop pins both ends to one snapshot. Reuse only within this request.
    first = wire.get('first_frame')
    for name in ('first_frame', 'last_frame'):
        path = wire.get(name)
        if not path:
            continue
        if name == 'last_frame' and path == first:
            wire[name] = wire['first_frame']
        else:
            wire[name] = 'data:image/png;base64,' + base64.b64encode(Path(path).read_bytes()).decode()
    audio=wire.pop('audio_file',None)
    if audio:
        wire['refs']=['data:audio/wav;base64,'+base64.b64encode(Path(audio).read_bytes()).decode()]
        wire['audio']='forced'
    else:wire['audio']=wire.get('audio','generate')
    if '_handoff' in wire:
        silent = not offline and 'refmod' not in wire and wire.get('audio') == 'none' and os.getenv('H3_BINARY_SILENT', '1') == '1'
        canvas = (os.getenv('H3_BINARY_CANVAS') == '1' and wire.get('_context')
                  and wire['_handoff'] == 'latent' and (wire.get('audio') == 'generate' or silent)
                  and not any(wire.get(k) for k in ('refs', 'first_frame', 'last_frame', 'audio_file'))
                  and all(type(v) in (str, int, float) for k, v in wire.items() if not k.startswith('_')))
        handoff.prepare(wire, binary=bool(photo or canvas))
    if offline is None and wire.get('size'):
        portrait_inputs(wire)
    return wire


def render_body(wire):
    """Pass validated binary inputs through without encoding them as JSON strings."""
    refs = wire.get('refs') or ()
    files = {}
    if refs and isinstance(refs[0], bytes):
        if len(refs) > 2 or not all(isinstance(ref, bytes) and ref for ref in refs):
            raise ValueError('Expected a portrait and optional voice')
        files['refs'] = ('portrait.png', refs[0], 'image/png')
    if isinstance(wire.get('canvas'), bytes):
        files['canvas'] = ('canvas.safetensors', wire['canvas'], 'application/x-safetensors')
    if not files:
        return dict(json=wire)
    fields = {k: str(v) for k, v in wire.items() if k not in files}
    if 'refs' in files and len(refs) == 2:
        # The split build preserves repeated refs in multipart insertion order.
        portrait = files.pop('refs')
        files = [('refs', portrait), ('refs', ('voice.wav', refs[1], 'audio/wav')), *files.items()]
    return dict(data=fields, files=files)


def _buffer_canvas(tela, wire):
    from . import engine
    return (tela == engine.LOCAL_URL and isinstance(wire.get('canvas'), bytes) and not wire.get('refs')
            and os.getenv('H3_TELA_BUFFER_CANVAS', '1') == '1')


async def _post_video(client, tela, wire, headers):
    """Send a bounded local canvas in one HTTPX body, preserving all form fields."""
    url = tela + '/v1/videos'
    body = render_body(wire)
    if _buffer_canvas(tela, wire):
        request = client.build_request('POST', url, headers=headers, **body)
        # The same multipart encoder otherwise issues many tiny writes. Stream
        # larger and unknown-length bodies to bound the extra in-memory copy.
        if 0 < int(request.headers.get('content-length', '0')) <= 4 * 1024 * 1024:
            await request.aread()
        return await client.send(request)
    return await client.post(url, headers=headers, **body)


# Exact milestones emitted by relay_progress in the local 0.5.19 fork.
# Intermediate block percentages and coalesced events cannot fill missing marks.
_NATIVE_MARKS = {5: 'encode_start', 15: 'encode_done', 18: 'sample_start',
                 86: 'decode_start', 95: 'decode_done', 99: 'render_done'}


async def native_notice(client, url, jid, early, marks=None):
    """The local split server sends one complete job object per data line."""
    try:
        async with client.stream('GET', url + '/events') as response:
            if response.status_code != 200 or not response.headers.get('content-type', '').startswith('text/event-stream'):
                return None
            async for line in response.aiter_lines():
                if not line.startswith('data:'):
                    continue
                item = json.loads(line[5:])
                if not isinstance(item, dict) or item.get('id') != jid:
                    return None
                status = item.get('status')
                if marks is not None and status == 'in_progress':
                    pct, elapsed = item.get('progress'), item.get('elapsed_s')
                    if (type(pct) is int and pct in _NATIVE_MARKS and type(elapsed) in (int, float)
                            and 0 <= elapsed < float('inf')):
                        marks.setdefault(_NATIVE_MARKS[pct], round(elapsed * 1000))
                if status in ('failed', 'cancelled'):
                    return item
                if early and status == 'encoding':
                    native = item.get('tela')
                    if isinstance(native, dict) and isinstance(native.get('io_ms'), (int, float)):
                        return item
                    return None
                if status == 'completed':
                    return item if isinstance(item.get('tela'), dict) else None
    except (httpx.HTTPError, ValueError, RecursionError):
        # Unsupported route, stale socket or incomplete event. Keep the job.
        return None


async def wait_video(client, url, job, *, early, notify, idle, cancelled, observe, fast_at,
                     writer=False, marks=None):
    """Race completion against bounded status checks, keeping cancellation responsive."""
    listener = None
    method, polls = 'poll', 0
    checked = time.perf_counter()
    try:
        while job['status'] not in ('completed', 'failed', 'cancelled'):
            if cancelled and cancelled():
                raise Superseded('newer revision or foreground ready')
            if (early and job['status'] == 'encoding') or (writer and job['status'] != 'encoding'):
                break
            # The file can already be ready after tail download. Check it once
            # before reopening a stream. Never subscribe to a queued job.
            if notify and (polls > 0 if writer else job['status'] == 'in_progress'):
                notify = False
                method = 'backup'
                listener = asyncio.create_task(native_notice(client, url, job['id'], early, marks))
            if writer:
                # A new stream observes completion even if it raced the tail
                # download. Keep the original 10 ms cadence on fallback.
                delay = .05 if listener else .01
            elif job['status'] == 'queued' and not idle:
                delay = .005
            else:
                delay = .02 if idle or time.perf_counter() >= fast_at else .1
            if listener is None:
                if not writer or polls:
                    await asyncio.sleep(delay)
            else:
                done, _ = await asyncio.wait((listener,), timeout=delay)
                if done:
                    event = listener.result()
                    listener = None
                    if event is not None:
                        observe(event)
                        return event, 'events', polls
                    method = 'fallback'
                elif not writer and time.perf_counter() - checked < .1:
                    continue
            response = await client.get(url)
            response.raise_for_status()
            job = response.json()
            checked = time.perf_counter()
            polls += 1
            observe(job)
        return job, method, polls
    finally:
        if listener is not None:
            listener.cancel()
            await asyncio.gather(listener, return_exceptions=True)


@cache
def _local_verify_context():
    # HTTPX loads the CA bundle even for loopback HTTP. Keep its verification
    # defaults and give each request its own connection pool and cookies.
    return httpx.create_ssl_context(trust_env=False)


def _tela_client(tela, timeout):
    from . import engine
    if tela == engine.LOCAL_URL and os.getenv('H3_TELA_CONTEXT_CACHE', '1') == '1':
        return httpx.AsyncClient(timeout=timeout, trust_env=False, verify=_local_verify_context())
    return httpx.AsyncClient(timeout=timeout, trust_env=False)


async def _render(tela,payload,out,on_health=None,cancelled=None,*,priority='dialogue',session_id=None,early=False,on_submit=None,allow_refmod=True,offline=None,game_session=None):
    from . import engine, handoff, h3_prompt
    timing={};entry=time.perf_counter()
    entry_epoch=time.time();stage_timestamps=[]
    def stage(name,a,b):
        stage_timestamps.append({'stage':name,'start_s':a-entry,'end_s':b-entry,'duration_s':b-a,
            'start_epoch':entry_epoch+a-entry,'end_epoch':entry_epoch+b-entry})
    binary_photo = os.getenv('H3_BINARY_PORTRAIT', os.getenv('H3_BINARY_CANVAS')) == '1'
    binary_pack = os.getenv('H3_BINARY_PACK') == '1'
    wire=await storage.run(lambda: prepare_wire(payload, allow_refmod=allow_refmod, offline=offline, binary_photo=binary_photo, binary_pack=binary_pack))
    started=time.perf_counter()
    timing['request_prepare_s']=started-entry
    stage('wire_prepare',entry,started)
    async with _tela_client(tela, httpx.Timeout(5,connect=2)) as client:
        while True:
            if cancelled and cancelled():raise Superseded('newer revision')
            try:
                health=await client.get(tela+'/health')
                if health.is_success and health.json().get('ready') and not health.json().get('jobs_in_progress') and not health.json().get('jobs_queued'):
                    health_before=health.json();break
            except httpx.ConnectError as e:raise RuntimeError('Tela 连接中断，本段未完成；服务恢复后可继续说话。') from e
            await asyncio.sleep(.1)
        ready_at=time.perf_counter();timing['ready_wait_s']=ready_at-started
        stage('http_client_health_ready',started,ready_at)
        if offline:offline.check_profile(tela,health_before)
        else:engine.check_profile(health_before)
        if on_health:on_health('before',health_before)
        degraded=health_before.get('residency',{}).get('degraded_reason','')
        if degraded:
            raise RuntimeError(f'Tela 已降级（{degraded}），空闲显存 {health_before.get("vram_free_mb","未测")} MiB；本段未提交，请检查其它进程占用。')
        export_tail=payload.get('_handoff')=='latent'
        anchor=payload.get('_anchor')
        capture=export_tail and anchor is not None and anchor['reference'] is None
        attempt = None
        if game_session is not None and offline is None:
            from . import game_accel
            attempt = await game_accel.plan(game_session, tela, health_before, payload)
        from . import lifecycle
        async def submit():
            if cancelled and cancelled():raise Superseded('session closed before submit')
            if on_submit:on_submit()
            lifecycle.log('submit',sid=session_id,priority=priority)
            headers={'X-H3-Tail':'7'} if export_tail else {}
            if early and export_tail:headers['X-H3-Early-Tail']='1'
            if capture:headers['X-H3-Anchor']='capture'
            if attempt:
                headers.update(attempt.headers())
            return await _post_video(client, tela, wire, headers)

        # Keep the acknowledgement alive long enough to DELETE our own job,
        # even when hangup arrives between POST and receipt of its id.
        submission=asyncio.create_task(submit())
        try:
            r=await asyncio.shield(submission)
        except asyncio.CancelledError:
            try:
                response=await submission
                if response.is_success:
                    jid=response.json()['id']
                    ack=await client.delete(tela+'/v1/videos/'+jid,timeout=1)
                    lifecycle.log('cancel',sid=session_id,job=jid,status=ack.status_code)
            except Exception:pass
            raise
        timing['post_s']=time.perf_counter()-ready_at
        if 'refmod' in wire and not r.is_success:
            if r.status_code in (400, 422) and 'refmod' in r.text.lower():
                raise RefModUnavailable()
            raise RuntimeError(f'Tela HTTP {r.status_code} during reference submission')
        if not r.is_success:raise RuntimeError(f'Tela {r.status_code}: '+r.text[:1200])
        job=r.json()
        from . import handoff
        published,skip=handoff.publication(payload)
        spark_config={k:wire[k] for k in engine.SPARK_KEYS}
        info=dict(attention=spark_config,job_id=job['id'], endpoint=tela+'/v1/videos',prompt=wire['prompt'],at=time.time(),
                  steps=wire['steps'],frames=wire['frames'],publish_frames=published,skip_frames=skip,
                  prefix_steps=handoff.PREFIX_STEPS if skip else 0,
                  handoff=payload.get('_handoff','off'),tail_header=r.request.headers.get('X-H3-Tail'),
                  canvas='canvas' in wire,binary_canvas=isinstance(wire.get('canvas'),bytes),refs=bool(wire.get('refs')),first_frame='first_frame' in wire,
                  bucket=wire.get('size'), prompt_version='v2' if h3_prompt.structured(wire['prompt']) else 'v1',
                  first_frame_present=bool(wire.get('first_frame')),
                  refs_count=sum(not ref.startswith(b'RIFF' if isinstance(ref, bytes) else 'data:audio/')
                                 for ref in wire.get('refs') or ()),
                  binary_portrait=isinstance((wire.get('refs') or [None])[0],bytes),
                  parent_sha256=payload.get('_digest'))
        info['generation']={k:wire[k] for k in sorted(engine.DEBUG_KEYS) if k in wire}
        if _buffer_canvas(tela, wire):
            # Both the task and its response own the uploaded request. Drop
            # them and the private wire copy before waiting for the render.
            del r, submission, wire['canvas']
        if anchor:
            info['anchor']=dict(mode='capture' if capture else 'apply',strength=anchor['strength'])
        try:
            from .pipeline import settle
            await settle(storage.run(storage.atomic_json,out.with_suffix('.submitted.json'),info))
            posted_at=time.perf_counter()
            stage('submit_http',ready_at,posted_at)
            queue_observation={'before_jobs_in_progress':health_before.get('jobs_in_progress'),
                'before_jobs_queued':health_before.get('jobs_queued'),'samples':[],
                'lower_bound_s':0.,'upper_bound_s':None}
            def observe(job):
                now=time.perf_counter();status=job['status']
                if not queue_observation['samples'] or queue_observation['samples'][-1]['status']!=status:
                    queue_observation['samples'].append({'offset_s':now-ready_at,'epoch':entry_epoch+now-entry,'status':status})
                if status=='queued':queue_observation['lower_bound_s']=max(0,now-posted_at)
                elif queue_observation['upper_bound_s'] is None:queue_observation['upper_bound_s']=now-ready_at
            observe(job)
            version = health_before.get('version')
            split_events = export_tail and version == '0.5.19'
            stock_events = not export_tail and version in ('0.6.3', '0.6.4')
            notify = (not offline and tela == engine.LOCAL_URL and (split_events or stock_events)
                      and os.getenv('H3_TELA_EVENTS', '1') == '1')
            marks = {} if split_events else None
            job, method, polls = await wait_video(
                client, tela+'/v1/videos/'+job['id'], job, early=early, notify=notify,
                idle=priority=='idle', cancelled=cancelled, observe=observe, marks=marks,
                fast_at=ready_at + (3.0 if skip and published==100 else 3.5))
            queue_observation.update(completion=method, status_polls=polls)
            if marks:
                queue_observation['native_progress_ms'] = marks
        except BaseException:
            # Delete only the job created by this call, including task timeout.
            # DELETE erases its health counter before CUDA actually stops.
            from . import timeline
            cancel_at=time.time();status=None
            try:status=(await client.delete(tela+'/v1/videos/'+job['id'],timeout=1)).status_code
            except httpx.HTTPError:pass
            lifecycle.log('cancel',sid=session_id,job=job['id'],status=status)
            timeline.emit('tela_cancel_request',cancel_at,time.time(),'net',job=job['id'],priority=priority,http_status=status,ack_is_not_gpu_completion=True)
            raise
        encoding=early and job['status']=='encoding'
        if 'refmod' in wire and job['status']=='failed':
            if re.search(r'\brefmod(?:s[/\\]|(?![\w-]))', str(job.get('error')), re.I):
                raise RefModUnavailable()
            raise RuntimeError('Tela reference render failed. Check private engine diagnostics.')
        if not encoding and job['status']!='completed':raise RuntimeError(json.dumps(job,ensure_ascii=False)[:1500])
        native=job.setdefault('tela',{})
        native.setdefault('steps', wire['steps'])
        steps=native.get('attention_steps') or []
        native['attention']=dict(**spark_config,source='native_block0' if steps else 'wire_only',
                                 rows=steps[0]['rows'] if steps else None,
                                 sparse_steps=[x['step'] for x in steps if x['sparse']] if steps else None)
        logging.getLogger('uvicorn.error').info("job=%s attention=%s steps=%s", job['id'],native['attention'],steps)
        done_at=time.perf_counter();timing['job_wait_s']=done_at-ready_at-timing['post_s']
        stage('job_queue_and_execution_observed',posted_at,done_at)
        extra={}
        if attempt and attempt.current():
            extra['game_accel'] = attempt.receipt(native)
            game_session.last_game_accel = dict(job_id=job['id'], mode_version=attempt.version,
                                                results=extra['game_accel'])
        elif game_session is not None:
            game_session.last_game_accel = None
        if encoding:
            extra['pending_media']=True
            native['early_io_ms']=native['io_ms']
        else:
            r=await client.get(tela+'/v1/videos/'+job['id']+'/content');r.raise_for_status()
            timing['download_s']=time.perf_counter()-done_at;disk_at=time.perf_counter()
            await settle(storage.run(storage.atomic_bytes,out,r.content))
            timing['write_s']=time.perf_counter()-disk_at
            stage('download',done_at,disk_at);stage('write_mp4',disk_at,time.perf_counter())
        if export_tail:
            tail_at=time.perf_counter()
            tail=await client.get(tela+'/v1/videos/'+job['id']+'/content?variant=h3-tail')
            tail.raise_for_status()
            extra['tail_bytes']=tail.content
            if capture:extra['anchor_reference']=handoff.anchor_reference(tail.content)
            logging.getLogger('uvicorn.error').info(
                "job=%s handoff=latent X-H3-Tail=%s canvas=%s refs=%s first_frame=%s parent=%s h3-tail=%d prefix_steps=%d frames=%d skip=%d publish=%d",
                job['id'],info['tail_header'],info['canvas'],info['refs'],info['first_frame'],
                info['parent_sha256'],len(tail.content),info['prefix_steps'],wire['frames'],skip,published)
            timing['tail_s']=time.perf_counter()-tail_at
            stage('download_tail',tail_at,time.perf_counter())
        after_at=time.perf_counter()
        try:health_after=(await client.get(tela+'/health')).json()
        except httpx.HTTPError as e:health_after={'measurement_error':str(e)}
        if on_health:on_health('after',health_after)
        stage('health_after',after_at,time.perf_counter())
    return {**extra,'http_wall_s':time.perf_counter()-started,'job':job,'timing':timing,'health_before':health_before,'health_after':health_after,
            'queue_observation':queue_observation,'stage_timestamps':stage_timestamps}

async def finish_native_media(tela, result, out):
    """Called only on the owning worker, before any publication or commit."""
    from . import engine
    from .pipeline import settle
    job = result['job']
    url = tela + '/v1/videos/' + job['id']
    start = time.perf_counter()
    async with asyncio.timeout(30), _tela_client(tela, 5) as client:
        observation = result.get('queue_observation', {})
        notify = (tela == engine.LOCAL_URL and observation.get('completion') == 'events'
                  and os.getenv('H3_TELA_EVENTS', '1') == '1'
                  and os.getenv('H3_TELA_WRITER_EVENTS', '1') == '1')
        final, method, polls = await wait_video(
            client, url, job, early=False, notify=notify, idle=False, cancelled=None,
            observe=lambda _: None, fast_at=0, writer=True)
        observation.update(writer_completion=method, writer_status_polls=polls)
        if final['status'] != 'completed' or final['id'] != job['id']:
            raise RuntimeError(f"Native writer failed: {final.get('error')}")
        response = await client.get(url+'/content')
        response.raise_for_status()
        await settle(storage.run(storage.atomic_bytes, out, response.content))
    job['tela'].update(final.pop('tela'))
    job.update(final)
    result['timing']['writer_wait_s'] = time.perf_counter()-start
    result['pending_media'] = False


async def finish_video(silent,audio,dest,duration):
    args=['ffmpeg','-hide_banner','-loglevel','error','-y','-i',silent]
    if audio:
        try: _gain=float(os.getenv('H3_OUTPUT_VOLUME_DB','-6'))
        except Exception: _gain=-6.0
        _af=['-af',f'volume={_gain}dB'] if _gain else []
        args+=['-i',audio,'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','128k','-ar','44100','-ac','2',*_af]
    else:args+=['-c:v','copy','-an']
    args+=['-t',str(duration),'-movflags','+faststart',dest]
    await command(args)

def fragment_mp4(path, keyframes=False):
    """Repackage published speech or silent AVC for MSE without decoding."""
    import av
    import io
    data = io.BytesIO()
    # Preserve MP4 edit lists for B-frame reordering and AAC priming. The
    # normal faststart file remains available to native Range clients.
    options = {'movflags': '+frag_keyframe+delay_moov+default_base_moof',
               'use_editlist': '1'}
    # A 250 ms cap splits a one-second GOP into dependent fragments. Keep
    # complete GOPs for ManagedMediaSource without changing a single packet.
    if not keyframes:
        options['frag_duration'] = '250000'
    with av.open(str(path)) as src, av.open(data, 'w', format='mp4', options=options) as dst:
        if [s.codec_context.name for s in src.streams] not in (['h264'], ['h264','aac']):
            raise ValueError('Expected AVC with optional AAC')
        tracks = [dst.add_stream_from_template(s) for s in src.streams]
        for packet in src.demux():
            if packet.dts is not None:
                packet.stream = tracks[packet.stream.index]
                dst.mux(packet)
    return data.getvalue()


_transcode_lock = threading.Lock()
# Independent CPU-only FFmpeg processes can overlap. Keep shared enhancement
# state serialized and bound CPU contention when multiple viewers are live.
_cpu_publish_slots = threading.BoundedSemaphore(2)


def publish_video(src, dst, target=None, *, plate=None, skip=0, fps=FPS, post=None, crf=None, entry=False,
                  encode_quality=None, balance=None, enhance=True, live_kbps=None):
    """Preserve native frame geometry; cap bitrate and put MP4 metadata first."""
    import os
    temp=storage.temporary(dst)
    try:
        options={}
        if live_kbps is not None:options['live_kbps']=live_kbps
        if not enhance:
            options['enhance']=False
            post=None
        if balance is not None:options['balance']=balance
        if crf is not None:options['crf']=crf
        if encode_quality:options['encode_quality']=encode_quality
        if post:options['post']=post
        if entry:options['entry']=True
        if target is not None:options['target']=target
        if skip:options['skip']=skip
        if fps!=FPS:options['fps']=fps
        if plate is not None:options['plate']=plate
        if os.getenv('H3_POST_OVERLAP') == '1':
            plain = not post and (not enhance or os.getenv('H3_SUBTITLE_REPAIR','1') != '1')
            queued = time.perf_counter()
            with (_cpu_publish_slots if plain else _transcode_lock):
                waited = time.perf_counter() - queued
                result=_publish_video(src,temp,**options)
            result['publish_wait_ms'] = round(1000 * waited, 3)
        else:
            result=_publish_video(src,temp,**options)
        os.replace(temp,dst)
        return result
    finally:temp.unlink(missing_ok=True)

def publication_options(width, height, quality='fast'):
    """Opt-in LAN delivery or publication-only quality mode."""
    if quality == 'quality':
        # Keep video + audio under a 1 Mbps website link; env can override for LAN.
        cap = os.getenv('H3_PUBLISH_QUALITY_MAXRATE') or '850k'
        preset = os.getenv('H3_PUBLISH_QUALITY_PRESET', 'medium')
        return cap, preset
    lan = os.getenv('H3_PUBLISH_PROFILE') == 'lan'
    # 1920k at 384x672, in 480k steps, bounded by the tested HD ceiling.
    units = min(12, max(4, round(width * height / (384 * 672 / 4)))) if lan else 1
    cap = os.getenv('H3_PUBLISH_MAXRATE', f'{480 * units}k')
    preset = os.getenv('H3_PUBLISH_PRESET', 'faster' if lan else 'veryfast')
    return cap, 'faster' if preset == 'faster' else 'veryfast'


def _publish_video(src,dst,target=None,plate=None,skip=0,fps=FPS,post=None,crf=None,entry=False,encode_quality=None,
                   *,offline_volume=None,balance=None,native_replay=False,enhance=True,live_kbps=None):
    import os, shutil, subprocess
    if (skip or fps!=FPS) and not target:raise ValueError('missing publication window')
    offline = offline_volume is not None
    # A replacement segment needs the original H.264 sample description so
    # StreamJoin can copy the untouched segments without a second encode.
    master = offline and not native_replay
    if not offline and not target and os.getenv('H3_TRANSCODE', '1') != '1':
        shutil.copyfile(src, dst)
        return {'transcoded': False}
    # Publish at the decoded size even if settings change during a render.
    import av
    with av.open(str(src)) as source:
        stream = source.streams.video[0]
        w, h = stream.width, stream.height
        has_audio = bool(source.streams.audio)
        # Tela's MP4 sample table already has the exact count. Do not open
        # a second decoder just to read it. Retain the probe for unindexed input.
        n = stream.frames if target and not offline and 'mp4' in source.format.name.split(',') else 0
    crf = os.getenv('H3_PUBLISH_CRF', '27') if crf is None else str(crf)
    br = '128' if master else os.getenv('H3_PUBLISH_AUDIO_KBPS', '48')
    vf='';audio=[];info={};drop=[]
    if target:
        if not n:
            cap = cv2.VideoCapture(str(src))
            try:
                n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            finally:
                cap.release()
        if fps!=FPS:
            from .handoff import IDLE_WINDOW, CONTINUOUS_WINDOW, FIRST_WINDOW, OVERLAP
            # Seed refresh generates every native frame from scratch. Retiming
            # preserves the displayed duration without cutting a latent prefix.
            allowed=(IDLE_WINDOW,CONTINUOUS_WINDOW,FIRST_WINDOW) if skip or not has_audio else (IDLE_WINDOW,)
            if (n,target,fps) not in allowed or skip not in (0,OVERLAP):
                raise ValueError('unexpected silent idle geometry')
        elif entry:
            from .handoff import OVERLAP, WINDOWS
            # One complete native window, then the existing synchronized
            # interior-frame / audio retime. Preserve both handoff endpoints.
            limit = 120 if (n, skip) == (124, 0) else WINDOWS[124][1]
            if (n,skip) not in ((124,0),(WINDOWS[124][0],OVERLAP)) or not 72 <= target <= limit:
                raise ValueError(f'unexpected world entry geometry {n} - {skip} -> {target}')
        elif skip:
            from .handoff import OVERLAP, WINDOWS
            if skip!=OVERLAP or (n,target) not in WINDOWS.values():
                raise ValueError(f'unexpected continuation geometry {n} - {skip} -> {target}')
        elif not has_audio and n in (124,141) and 72<=target<=119:
            pass  # Full replacement for a silent directed segment.
        elif target!=100 or n not in (100,107):raise ValueError(f'unexpected head geometry {n} -> {target}')
        info['native_frames']=n
        if n!=target:
            # Remove the frozen prefix once, then retime only the new region.
            # A short head drops two interior frames (102 -> 100).
            fresh=n-skip
            interior=[round((i+.5)*fresh/(fresh-target)) for i in range(fresh-target)]
            if entry and interior:
                # For 6 s split over two shots, rounding can select the
                # last frame. Keep it aligned with the next latent anchor.
                interior[-1] = min(interior[-1], fresh-2)
            drop=list(range(skip))+[skip+i for i in interior]
            filters=[]
            if skip:
                vf=f'trim=start_frame={skip},'
                filters.extend([f'atrim=start={skip/FPS}', 'asetpts=PTS-STARTPTS'])
            if interior:
                vf+="select='not("+'+'.join(f'eq(n,{i})' for i in interior)+")',"
                filters.append(f'atempo={fresh/target}')
            if fps!=FPS:
                vf+=f'settb=expr=1/{fps},setpts=N,'
                audio=['-an','-r',str(fps)]
            else:
                vf+='setpts=N/(24*TB),'
                audio=['-af',','.join([*filters,'apad',f'atrim=duration={target/FPS}'])]
    if has_audio and '-an' not in audio:
        try:
            from . import engine as _eng
            _pct = offline_volume if offline else _eng.public_config(_eng.load()).get('debug', {}).get('output_volume', 50)
            _pct = float(_pct)
        except Exception:
            _pct = 50.0
        _pct = max(0.0, min(100.0, _pct))
        gain = 0.
        if balance is not None and not offline and not entry and fps == FPS and _pct > 0:
            info['dialogue_balance'] = balance.process(src, skip, 100. if _pct >= 99.5 else _pct)
            gain = info['dialogue_balance']['db']
        elif balance is not None:
            balance.reset()
        if _pct <= 0:
            _vol = 'volume=0'
        elif _pct >= 99.5:
            _vol = f'volume={gain:.2f}dB' if gain else ''
        else:
            import math
            _vol = f'volume={20 * math.log10(_pct / 100.0)+gain:.2f}dB'
        if _vol:
            if audio and audio[0] == '-af':
                audio = ['-af', audio[1] + ',' + _vol]
            elif not audio:
                audio = ['-af', _vol]
    maxrate, live_preset = publication_options(w, h, encode_quality or 'fast')
    # Adapt the one existing encode only. Never raise a configured ceiling,
    # change resolution, change the frame clock or re-encode a published file.
    if live_kbps is not None and not offline and crf != '0':
        if maxrate.endswith('k') and maxrate[:-1].isdigit():
            maxrate = f'{min(int(maxrate[:-1]),live_kbps)}k'
        info['gop'] = 12
        info['delivery_maxrate'] = maxrate
    info.update(transcoded=True, width=int(w), height=int(h), crf=int(crf))
    repair = enhance and not offline and fps==FPS and os.getenv('H3_SUBTITLE_REPAIR', '1') == '1'
    if fps==FPS and not repair and (w,h)!=(320,512):
        info['subtitle_repair'] = {'skipped': 'disabled', 'size': f'{w}x{h}'}
    if repair and (w,h) != (512,320):
        info['subtitle_repair'] = {'skipped': 'calibrated for landscape 512x320 only', 'size': f'{w}x{h}'}
        logging.getLogger(__name__).info('subtitle_repair_skip %s %sx%s', src, w, h)
    elif repair:
        started = time.perf_counter()
        try:
            from . import adaptive
            frames = adaptive.decode(src, short_head=bool(audio))
            decoded = time.perf_counter()
            ref = None
            if plate:
                img = cv2.imread(str(plate))
                if img is not None:
                    img = cv2.resize(img, (512, 320), interpolation=cv2.INTER_LANCZOS4)
                    ref = cv2.cvtColor(img, cv2.COLOR_BGR2YUV_I420)
            changed, wide = adaptive.apply(frames, ref)
        except Exception as exc:
            # The original source is still intact, even if a late patch failed.
            reason = f'{type(exc).__name__}: {exc}'
            logging.getLogger(__name__).warning('subtitle_repair_fallback %s: %s', src, reason)
            info['subtitle_repair'] = {'fallback': reason}
        else:
            info['subtitle_repair'] = {
                'frames': changed, 'wide_frames': wide, 'decode_ms': (decoded-started)*1000,
                'repair_ms': (time.perf_counter()-decoded)*1000,
            }
            _encode_native(src, dst, frames, drop, audio, info, maxrate, br, live_preset)
            return info

    scale = f'scale={w}:{h}:flags=lanczos+accurate_rnd+full_chroma_int'
    # x264 lossless requires High 4:4:4 Predictive and cannot use VBV.
    limits = [] if master or crf == '0' or not maxrate else ['-maxrate', maxrate, '-bufsize', maxrate, '-profile:v', 'main']
    if master: preset = 'medium'
    elif encode_quality == 'quality': preset = live_preset
    else: preset = 'veryfast' if not limits else live_preset
    output = ['-c:v', 'libx264', '-preset', preset,
            '-crf', crf, *limits, '-pix_fmt', 'yuv420p', '-g', str(info.get('gop',24)),
            '-c:a', 'aac', '-b:a', f'{br}k', '-ac', '1', '-movflags', '+faststart', str(dst)]
    if master:
        output[2:2] = ['-threads', '4']
    if post:
        from . import postprocess
        try:
            encode = postprocess.encode_replay if offline else postprocess.encode
            if native_replay:
                encode = postprocess._encode  # CPU only, without the live worker lock.
            info['postprocess'] = encode(src, post, set(drop), fps, target, audio, ['-vf', scale, *output])
            return info
        except Exception as exc:
            logging.getLogger('uvicorn.error').exception('postprocess_fallback %s', src)
            info['postprocess'] = {'fallback': type(exc).__name__}
    args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(src), *audio,
            '-vf', vf + scale, *output]
    subprocess.run(args, check=True)
    return info


def _head_audio(source, stream, output, filters):
    """Run the existing 107->100 FFmpeg audio filter and AAC encode once."""
    import av
    graph = av.filter.Graph()
    nodes = [graph.add_abuffer(template=stream)]
    for spec in filters.split(','):
        name, _, args = spec.partition('=')
        nodes.append(graph.add(name, args or None))
    nodes.extend([graph.add('aformat', 'sample_fmts=fltp:channel_layouts=mono'),
                  graph.add('abuffersink')])
    graph.link_nodes(*nodes)
    graph.configure()
    for frame in source.decode(stream):
        graph.push(frame)
    graph.push(None)
    packets = []
    while True:
        try:
            frame = graph.pull()
        except av.error.EOFError:
            break
        packets.extend(output.encode(frame))
    packets.extend(output.encode())
    return packets


def _encode_native(src, dst, frames, drop, audio, info, maxrate, br, preset='veryfast'):
    """Feed the decoded frames directly to FFmpeg's libx264 via PyAV."""
    import av
    from fractions import Fraction
    from concurrent.futures import ThreadPoolExecutor

    options = {'movflags': '+faststart'}
    if not drop:
        # Avoid rounding the final native frame in the MP4 edit list.
        options['movie_timescale'] = '7056000'
    with av.open(str(src)) as source, av.open(str(dst), 'w', options=options) as out:
        video = out.add_stream('libx264', rate=FPS)
        video.thread_type = 'FRAME'
        video.width, video.height = info['width'], info['height']
        video.pix_fmt = 'yuv420p'
        options = {'preset': preset, 'crf': str(info['crf']), 'g': str(info.get('gop',24))}
        if info['crf'] != 0 and maxrate:
            options.update(maxrate=maxrate, bufsize=maxrate, profile='main')
        video.options = options
        track = next(iter(source.streams.audio), None)
        if track and drop:
            sound = out.add_stream('aac', rate=track.rate)
            sound.layout = 'mono'
            sound.bit_rate = int(br)*1000
        elif track:
            sound = out.add_stream_from_template(track)
        out.start_encoding()
        # Each codec has a single owner. Only this thread touches the muxer.
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(_head_audio, source, track, sound, audio[1]) if track and drop else None
            kept = (row for i, row in enumerate(frames) if i not in drop)
            for i, row in enumerate(kept):
                frame = av.VideoFrame.from_numpy_buffer(row, format='yuv420p')
                if (video.width, video.height) != (frame.width, frame.height):
                    frame = frame.reformat(video.width, video.height, interpolation='LANCZOS')
                frame.pts, frame.time_base = i, Fraction(1, FPS)
                out.mux(video.encode(frame))
            out.mux(video.encode())
            if task:
                out.mux(task.result())
            elif track:
                for packet in source.demux(track):
                    if packet.dts is not None:
                        packet.stream = sound
                        out.mux(packet)
