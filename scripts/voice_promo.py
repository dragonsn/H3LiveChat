"""Edit the recorded UI and its matching native video segments."""
import argparse
import json
import math
import re
import subprocess
import textwrap
import wave
from pathlib import Path

import cv2
import numpy as np
from voice_framing import promo_shot

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT/'docs/voice-regression-20261218'
RATE = 48000
FPS = 25


def run(*args):
    subprocess.run(['ffmpeg','-y','-hide_banner','-loglevel','error',*map(str,args)], check=True)


def read(path):
    return json.loads(path.read_text('utf8'))


def offset(video, row, shot):
    # Chromium's video clock starts before performance.timeOrigin. Recover that
    # offset by matching a playing screenshot, with no changes to the page.
    img = cv2.imread(str(shot))
    t = row['first_at_ms']/1000 + .6
    video.set(cv2.CAP_PROP_POS_MSEC, (t-.6)*1000)
    def small(a):
        return cv2.resize(a, (144,96), interpolation=cv2.INTER_AREA)
    target = small(img)
    matches = []
    for _ in range(210):
        ok, frame = video.read()
        if not ok:
            break
        delta = video.get(cv2.CAP_PROP_POS_MSEC)/1000-t
        matches.append((float(cv2.absdiff(small(frame),target).mean()), delta))
    return min(matches)


def sync(folder, rows):
    result = {}
    for group in sorted({r['group'] for r in rows if r.get('first_at_ms')}):
        video = cv2.VideoCapture(str(folder/'raw'/(group+'.webm')))
        matches = {}
        for r in rows:
            if r.get('group')==group and r.get('first_at_ms') and 'error' not in r:
                matches[r['id']] = offset(video,r,folder/'screens'/(r['id']+'.jpg'))
        video.release()
        result[group] = dict(offset=round(float(np.median([x[1] for x in matches.values()])),3),matches=matches)
        print(group,result[group],flush=True)
    (folder/'sync.json').write_text(json.dumps(result,indent=2),'utf8')
    return result


def pcm(path):
    buf = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar',str(RATE),
                                   '-f','f32le','-'])
    return np.frombuffer(buf,dtype='<f4').copy()


def store(path, audio):
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,RATE,0,'NONE','NONE'))
        f.writeframes((np.clip(audio,-1,1)*32767).astype('<i2').tobytes())


def normalize(x, level=.115):
    return x*min(8,level/(float(np.mean(x*x))**.5+.0001),.91/(np.max(np.abs(x))+.0001))


def mix(track, x, start):
    i = round(start*RATE)
    if i<0:
        x=x[-i:]
        i=0
    if len(track)>i:
        track[i:i+len(x)] += x[:len(track)-i]


def ramp(x, seconds=.06):
    n = min(round(seconds*RATE), len(x)//2)
    if n:
        x[:n] *= np.linspace(0,1,n)
        x[-n:] *= np.linspace(1,0,n)
    return x


def cue(folder,key):
    x=pcm(folder/'audio'/(key+'.wav'))
    ix=np.where(np.abs(x)>.009)[0]
    return normalize(x[ix[0]-3600:ix[-1]+6000])


def soundtrack(seconds):
    # Original quiet electric-piano pattern, 100 bpm, Dmaj9 / Bm7 / Gmaj7 / A6.
    out=np.zeros(round(RATE*seconds),np.float32)
    for bar in range(math.ceil(seconds/2.4)):
        chord=((38,54,57,61,64),(35,54,57,59,62),(31,50,55,59,66),(33,52,57,61,66))[bar%4]
        for beat,degree in ((0,0),(0,1),(.5,2),(1,3),(1.75,4),(2.5,2),(3.5,3)):
            hz=440*2**((chord[degree]-69)/12)
            t=np.arange(round(2*RATE))/RATE
            phase=2*math.pi*hz*t
            y=(np.sin(phase+.25*np.sin(2*phase))+.22*np.sin(phase*2.002))
            y*=np.exp(-t*(2.3 if degree else 1.6))*(1-np.exp(-t*100))
            mix(out,ramp(y*.022),bar*2.4+beat*.6)
    return ramp(out,.75)

def mux(folder, name, sequence, mix_file):
    # Keep the spoken English transcript selectable alongside the on-screen labels.
    run('-f','concat','-safe','0','-i',sequence,'-i',mix_file,'-i',folder/(name+'.srt'),
        '-map','0:v','-map','1:a','-map','2:s','-c:v','copy','-c:a','aac','-b:a','160k',
        '-c:s','mov_text','-metadata:s:s:0','language=eng','-metadata:s:a:0','language=eng',
        '-disposition:s:0','0','-movflags','+faststart',folder/(name+'.mp4'))


def assemble(folder,specs,audio):
    cache=folder/'cache'
    cache.mkdir(exist_ok=True)
    (folder/'edit.json').write_text(json.dumps(specs,ensure_ascii=False,indent=2),'utf8')
    files=[promo_shot(folder,s,i,len(specs)-1) for i,s in enumerate(specs)]
    (cache/'concat.txt').write_text(''.join("file '"+x.name+"'\n" for x in files),'ascii')
    store(cache/'mix.wav',audio)
    mux(folder,'promo',cache/'concat.txt',cache/'mix.wav')



def horizontal(folder, specs, audio):
    """A full-width 16:9 edit using the original game clips."""
    work=folder/'cache'
    clips=[]
    tracks=[]
    games=[s for s in specs if s['group']=='landscape']
    for i,s in enumerate(games,1):
        clips.append(promo_shot(folder,s,i,len(games),wide=True))
        start=round(s['at']*RATE)
        tracks.append(audio[start:start+round(s['length']*RATE)])
    (work/'wide.txt').write_text(''.join("file '"+x.name+"'\n" for x in clips),'ascii')
    store(work/'wide.wav',ramp(np.concatenate(tracks),.12))
    mux(folder,'promo-landscape',work/'wide.txt',work/'wide.wav')


def plan(folder, data, offsets):
    rows={r['id']:r for r in data['cases']}
    if 'wave' not in rows or 'hello' not in rows or 'arena' not in rows:
        raise ValueError('Both cuts require a complete --suite full capture')
    if rows['hello']['layout']['viewport']!=[390,844]:
        raise ValueError('This edit uses a portrait opening viewport')
    specs=[]
    sound=[]
    clock=0
    runtime=ROOT/'releases'/data['release']/'runtime'

    def add(key,title,line='',duration=4,source=None,point='first_at_ms',shift=0,voice=False,reply=False,group=None):
        nonlocal clock
        r=rows[source or key]
        group=group or r['group']
        duration=round(duration*FPS)/FPS
        begin=r[point]/1000+shift
        start=begin+offsets[group]['offset']
        spec=dict(key=key,group=group,start=start,length=duration,title=title,line=line or r['say'],at=round(clock,3))
        specs.append(spec)
        if voice:
            text=cue(folder,source or key)
            require_time=len(text)/RATE+.12
            if require_time>duration:
                raise ValueError((key,'Cue longer than cut',require_time))
            sound.append((text,clock+.09))
            spec['cue']=source or key
            spec['speech']=[dict(start=.09,end=min(duration,.25+len(text)/RATE),text=spec['line'])]
        if reply:
            if not re.fullmatch('[a-f0-9]{12}',r['sid']):
                raise ValueError(r['sid'])
            log=read(folder/'logs'/(r['id']+'.json'))
            captions={e['sequence']:e.get('text','').strip() for e in log['events'] if e['event']=='segment'}
            for m in log['marks']:
                if m['name']!='first_frame':
                    continue
                f=runtime/r['sid']/f"{int(m['sequence']):04}.mp4"
                start_audio=m['at_ms']/1000-begin-m['media_time']
                if start_audio>=duration:
                    continue
                wav=folder/'cache'/f"{r['id']}-{m['sequence']}.wav"
                if not wav.exists():
                    store(wav,pcm(f))
                track=normalize(pcm(wav))
                start=max(0,start_audio)
                end=min(duration,start_audio+len(track)/RATE)
                if end-start<.18:
                    continue
                if captions.get(m['sequence']):
                    spec.setdefault('speech',[]).append(dict(start=start,end=end,text=captions[m['sequence']]))
                part=np.zeros(round(duration*RATE),np.float32)
                mix(part,track,start_audio)
                sound.append((ramp(part),clock))
                if start_audio+len(track)/RATE>0:
                    spec.setdefault('original',[]).append(str(wav.name))
        clock+=duration

    def spoken_start(key):
        row=rows[key]
        ms=next(m['at_ms'] for m in read(folder/'logs'/(key+'.json'))['marks'] if m['name']=='input_submit')
        return (ms-row['start_ms'])/1000-len(cue(folder,key))/RATE-.12

    def playback(key, limit):
        row=rows[key]
        log=read(folder/'logs'/(key+'.json'))
        ends=[m['at_ms'] for m in log['marks'] if m['name']=='speech_end' and m.get('sequence')]
        return min(limit,(max(ends)-row['first_at_ms'])/1000+.12)

    add('intro','','H3 Live Chat',3.0,'scene',shift=.35)
    add('listen','Speak into the mic',duration=3.8,source='hello',point='start_ms',shift=spoken_start('hello'),voice=True)
    add('hello','Meet your AI character','Watch the reply as it happens.',playback('hello',10.5),shift=-.05,reply=True)
    add('ask','Live captions','Turn captions on or off mid-sentence.',3.6,shift=-.15)
    add('history','Recent conversations','Review your last two exchanges.',2.36,'ask','history_ms',.02)
    add('stop','Stop playback','Tap Stop to cut a reply short.',2.16,point='stop_ms',shift=-.85)
    if 'size-base' in rows:
        add('vertical','Portrait mode','Choose a taller frame in Settings.',2.3,'size-base','at_ms',group='base')
    add('cast','Switch characters',duration=4.04,shift=-.25,voice=True)
    add('return','Bring Einstein back',duration=3.72,shift=-.55,voice=True)
    add('scene','Change the setting',duration=4.24,shift=-.6,voice=True)
    add('outfit','Try a new outfit',duration=3.84,shift=-.22,voice=True)
    add('anime','Change the art style',duration=4.12,shift=-.55,voice=True)
    add('sing-in','Request a song','Please sing the words, “Stars dance above the sea.”',4.56,'sing','start_ms',spoken_start('sing'),True)
    add('sing','Hear it sung','Stars dance above the sea.',playback('sing',6),shift=-.05,reply=True)
    add('long','Tell a story','Follow one story across several clips.',playback('long',16.2),shift=-.05,reply=True)
    add('horizontal','Switch to landscape','Choose the wider frame in Settings.',2.32,'size-portrait','at_ms',group='portrait')
    city_marks=read(folder/'logs/city.json')['marks']
    frames=[m['at_ms'] for m in city_marks if m['name']=='first_frame']
    ends=[m['at_ms'] for m in city_marks if m['name']=='speech_end' and m.get('sequence')]
    split=(frames[1]-frames[0])/1000
    add('city','Enter the game','A neon city comes to life.',split+.05,shift=-.05,reply=True)
    add('streets','Explore the city','The next scene renders as you watch.',
        (ends[1]-frames[1])/1000,'city',shift=split,reply=True)
    add('sit','Take a seat',duration=4.52,shift=.85,voice=True)
    add('stand','Back on the street',duration=3.84,voice=True)
    add('prop','Pick up a prop',duration=4.6,voice=True)
    add('arena','Step into the ring','Switch to a side-view arcade fighting game on a rooftop.',duration=5.52,voice=True)
    add('power','Keep the action going',duration=5.44,voice=True)
    add('wave','Back to portrait','Wave goodbye.',playback('wave',5.4),shift=-.08,reply=True)
    if not 60<=clock<=120:
        raise ValueError(f'Check the edit duration ({clock:.2f} seconds)')
    audio=soundtrack(clock)
    for x,t in sound:
        mix(audio,x,t)
    return specs,audio


def subtitles(path, specs):
    def stamp(seconds):
        minutes,ms=divmod(round(seconds*1000),60000)
        return f'{minutes//60:02}:{minutes%60:02}:{ms//1000:02},{ms%1000:03}'
    clock=0
    lines=[]
    for spec in specs:
        items=spec.get('speech',[])
        for i,item in enumerate(items):
            end=min(item['end'],items[i+1]['start']) if i+1<len(items) else item['end']
            times=f"{stamp(clock+item['start'])} --> {stamp(clock+end)}"
            text=textwrap.fill(item['text'],42,break_long_words=False)
            lines.append(f'{len(lines)+1}\n{times}\n{text}\n')
        clock+=spec['length']
    path.write_text('\n'.join(lines),'utf8')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path,nargs='?',default=DOC)
    ap.add_argument('--resync',action='store_true')
    ap.add_argument('--sync-only',action='store_true')
    args=ap.parse_args()
    f=args.folder.resolve()
    data=read(f/'report.json')
    (f/'cache').mkdir(exist_ok=True)
    offsets=sync(f,data['cases']) if args.resync or not (f/'sync.json').exists() else read(f/'sync.json')
    if not args.sync_only:
        specs,audio=plan(f,data,offsets)
        subtitles(f/'promo.srt',specs)
        subtitles(f/'promo-landscape.srt',[s for s in specs if s['group']=='landscape'])
        assemble(f,specs,audio)
        horizontal(f,specs,audio)
