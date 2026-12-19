"""Make the 9:16 story cut from real microphone takes, v2 recordings and matching audio."""
import argparse
import json
import re
import shutil
from pathlib import Path

import numpy as np
from voice_framing import story_shot, run

from voice_promo import (DOC, ROOT, RATE, FPS, read, sync, store, cue, ramp,
                         mix, normalize, pcm, subtitles, mux)
from voice_review import build
from voice_verify import probe, check_subtitles

REFERENCE = ROOT/'releases/latent-20261214-live/runtime/cde8f55959ca/0439.mp4'


def plan(folder, data, offsets):
    cache = folder/'cache'
    runtime = ROOT/'releases'/data['release']/'runtime'
    commands = read(folder/'commands.json')
    rows = {r['id']:r for r in data['cases']}
    shots = []
    audio = []
    now = 0

    def add(kind, group, start, seconds, title, line, sound=None, origin=None):
        nonlocal now
        seconds = round(seconds*FPS)/FPS
        item = dict(key=key, index=idx, kind=kind, group=group, start=round(start,3),
                    at=round(now,3), length=seconds, title=title, line=line)
        if sound is not None:
            item['sound'] = origin
            if line:
                item['speech'] = [dict(start=0,end=seconds,text=line)]
            audio.append((now, ramp(sound[:round(seconds*RATE)].copy(),.025)))
        shots.append(item)
        now += seconds

    key,idx = 'cover',0
    ref = cache/'reference.mp4'
    if not ref.exists() and REFERENCE.is_file():
        shutil.copyfile(REFERENCE,ref)
    add('opening','reference' if ref.is_file() else 'portrait',
        .4 if ref.is_file() else offsets['portrait']['offset']+rows['recast']['first_at_ms']/1000,
        3.8,'Tifa across worlds','Two games. One film. All by voice.')
    for idx,spec in enumerate(commands,1):
        key = spec['id']
        r = rows[key]
        g = r['group']
        delta = offsets[g]['offset']
        log = read(folder/'logs'/(key+'.json'))
        marks = log['marks']
        first = [m for m in marks if m['name']=='first_frame']
        if not first:
            raise ValueError(f'No footage for {key}. Keep the report and inspect the failed turn.')
        if key=='recast' and 'size-landscape' in rows:
            sw=rows['size-landscape']
            add('settings','landscape',sw['at_ms']/1000+offsets['landscape']['offset'],2.24,
                'From game to film','Switch to portrait in Settings and reconnect.')
        voice = cue(folder,key)
        ms = next(m['at_ms'] for m in marks if m['name']=='input_submit')
        begin = max(r['start_ms']/1000,ms/1000-len(voice)/RATE-.28)
        line = spec['say']
        if key=='leap':
            line = 'As Tifa on the floating islands, jump across the gap and shout “Here we go!” in English.'
        elif line.startswith('As Tifa '):
            line = line.replace('As Tifa ','As Tifa, ',1)
        add('request',g,begin+delta,len(voice)/RATE+1.05,spec['title'],line,
            np.pad(voice,(int(RATE*.27),0)),'audio/'+key+'.wav')
        # Preserve complete shots. Use more of the opening cutscenes, without the generation waits.
        spoken = {e['sequence'] for e in log['events'] if e['event']=='segment' and e.get('text')}
        chosen = first[:3 if spec.get('world') else 2]
        if spoken and not any(m['sequence'] in spoken for m in chosen):
            chosen[-1] = next(m for m in first if m['sequence'] in spoken)
        if not re.fullmatch('[0-9a-f]{12}',r['sid']):
            raise ValueError(r['sid'])
        # Use just one take per line. The uncut in-world version stays in the player.
        if spec['language']=='ja' and (folder/'closeups.json').is_file():
            alt=read(folder/'closeups.json').get(key)
            if alt and alt['request']==spec['say']:
                add('alternate','studio',alt['start'],alt['length'],'Japanese close-up',
                    alt['line'],normalize(pcm(folder/alt['sound'])),alt['sound'])
                continue
        for m in chosen:
            seq = int(m['sequence'])
            seg = next(e for e in log['events'] if e['event']=='segment' and e['sequence']==seq)
            saved = cache/f'{key}-{seq}.wav'
            if not saved.exists():
                store(saved,pcm(runtime/r['sid']/f'{seq:04}.mp4'))
            part = normalize(pcm(saved))
            start = m['at_ms']/1000-m['media_time']
            length = len(part)/RATE
            pos = first.index(m)
            if pos+1<len(first):
                length = min(length,first[pos+1]['at_ms']/1000-start)
            line = seg.get('text','').strip()
            if spec['language']=='ja' and re.search(r'[\u3040-\u30ff\u3400-\u9fff]',line):
                line = spec['subtitle']
            add('response',g,delta+start,length,spec['title'],line,part,'cache/'+saved.name)
    mixdown = np.zeros(round(now*RATE),dtype=np.float32)
    for t,track in audio:
        mix(mixdown,track,t)
    return shots,mixdown


def render(folder, shots, audio):
    cache = folder/'cache'
    files = []
    count = len(read(folder/'commands.json'))
    rows={r['id']:r for r in read(folder/'report.json')['cases']}
    for i,shot in enumerate(shots):
        files.append(story_shot(folder,shot,i,count,rows))
    (cache/'cuts.txt').write_text(''.join("file '"+p.name+"'\n" for p in files),'ascii')
    store(cache/'mix.wav',audio)
    subtitles(folder/'story.srt',shots)
    mux(folder,'story',cache/'cuts.txt',cache/'mix.wav')
    meta=probe(folder/'story.mp4')
    meta['subtitles']=check_subtitles(folder/'story.srt',meta['seconds'])
    meta['chapters']=count
    meta['sound']='Original microphone requests and captured clip audio only'
    if list(meta['pixels'])!=[720,1280] or abs(meta['seconds']-len(audio)/RATE)>.08 or meta['seconds']<=113.56:
        raise ValueError(meta)
    (folder/'media.json').write_text(json.dumps(meta,indent=2),'utf8')
    print(meta,flush=True)


def export_frames(folder, shots):
    # Keep the shared evidence index for the release. Independent runs stay self-contained.
    release=folder==(DOC/'story').resolve()
    dest=(folder.parent if release else folder)/'frames'
    dest.mkdir(exist_ok=True)
    index=dest/'index.json'
    src='story/story.mp4' if release else 'story.mp4'
    entries=[item for item in read(index) if item['video']!=src] if index.is_file() else []
    samples=[('04-platform','leap','response',1.84),('05-fight','kick','response',3.4),
             ('06-japanese','japan','alternate',2.86),('07-settings','recast','settings',.80),
             ('08-request','kick','request',3.44),('09-tifa','recast','response',1.42),
             ('10-cover','cover','opening',1.6)]
    for name,key,kind,offset in samples:
        choices=[s for s in shots if s['key']==key and s['kind']==kind]
        if not choices and kind=='alternate':
            choices=[s for s in shots if s['key']==key and s['kind']=='response']
        if not choices:
            continue
        shot=choices[0]
        t=round(shot['at']+min(offset,shot['length']-.04),2)
        run('-ss',t,'-i',folder/'story.mp4','-frames:v',1,dest/(name+'.png'))
        entries.append(dict(file=name+'.png',video=src,seconds=t))
    index.write_text(json.dumps(entries,indent=2),'utf8')
    run('-i',dest/'09-tifa.png','-i',dest/'05-fight.png','-i',dest/'06-japanese.png',
        '-filter_complex','[0:v][1:v][2:v]hstack=inputs=3,scale=1080:640:flags=lanczos',
        '-frames:v',1,dest/'story-preview.png')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder',type=Path,nargs='?',default=DOC/'story')
    ap.add_argument('--plan-only',action='store_true')
    args=ap.parse_args()
    folder=args.folder.resolve()
    data=read(folder/'report.json')
    if not data.get('restored'):
        raise ValueError('Review the failed cleanup before editing')
    offsets=read(folder/'sync.json') if (folder/'sync.json').exists() else sync(folder,data['cases'])
    from voice_story_frames import dialogue_frames
    dialogue_frames(folder)
    shots,mixdown=plan(folder,data,offsets)
    (folder/'edit.json').write_text(json.dumps(shots,indent=2,ensure_ascii=False),'utf8')
    if not args.plan_only:
        render(folder,shots,mixdown)
        export_frames(folder,shots)
        build(folder,'report.json')


if __name__=='__main__':
    main()
