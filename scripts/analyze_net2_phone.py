"""Numerical evidence for the 83.9 s recording. Never export clips, text or credentials."""
import argparse
import datetime as dt
import json
from statistics import median
import subprocess
from pathlib import Path

import cv2
import numpy as np
from scipy.signal import correlate
from analyze_phone_stutter import audio, edges

def local(t):
    return dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=8))).isoformat(timespec='milliseconds')

def submit_frames(movie):
    """Locate the transcript update and form clear in this particular recording."""
    cap=cv2.VideoCapture(str(movie))
    assert int(cap.get(3))==540 and int(cap.get(4))==1168 and cap.get(5)==30
    start=43*30
    cap.set(cv2.CAP_PROP_POS_FRAMES,start)
    changes=[]
    for i in range(start,start+45):
        ok, frame=cap.read()
        assert ok
        if i>start:
            diff=cv2.absdiff(frame,previous)
            changes.append((i,float(diff[402:557,0:540].mean()),float(diff[310:392,24:400].mean())))
        previous=frame
    cap.release()
    def change(column):
        i=next(i for i,*values in changes if values[column]>5)
        return dict(frame=i,seconds=round(i/30,4))
    return dict(transcript_updated=change(0),input_cleared=change(1))

def match(samples,path):
    source=audio(path)
    first,last=edges(source)
    # Search for an interior two-second excerpt in the unmodified MOV audio.
    a=first+150
    ref=source[a*16:(a+2000)*16]
    corr=correlate(samples,ref,mode='valid',method='fft')
    k=int(np.argmax(corr))
    rho=float(corr[k]/(np.linalg.norm(ref)*np.linalg.norm(samples[k:k+len(ref)])))
    start=k/16-a
    row=dict(rho=round(rho,4),source_first_ms=first,source_last_ms=last)
    if rho>.8:
        row.update(movie_zero_ms=round(start,1),movie_first_ms=round(start+first,1),
                   movie_last_ms=round(start+last,1))
    return row

def analyze(movie,session):
    events=list(map(json.loads,(session/'events.jsonl').read_bytes().splitlines()))
    assert events[-1]['event']=='session_closed'
    marks=[m for e in events if e['event']=='browser' for m in e['items']]
    build=next(m['build'] for m in marks if m['name']=='app_build')
    assert build=='20261215-net2'
    rows=[]
    for line in (session.parent/'pipeline_timeline.jsonl').read_bytes().splitlines():
        if session.name.encode() not in line:continue
        e=json.loads(line)
        if e.get('session')!=session.name:continue
        if e['stage'] not in ('llm_total','unified_model','tela_http_total','tela_job_active',
                              'publish_transcode','audio_presence_check'):continue
        rows.append(dict(revision=e['revision'],seq=e.get('sequence'),stage=e['stage'],
                         start=local(e['start']),end=local(e['end']),
                         ms=round(1000*(e['end']-e['start']),1)))
    samples=audio(movie)
    frames=samples[:len(samples)//160*160].reshape(-1,160)
    rms=np.sqrt(np.mean(frames**2,axis=1))
    gaps={}
    for level in (.0001,.001,.008,.02):
        voiced=np.flatnonzero(rms>level)
        gaps[str(level)]=[[int(a+1)*10,int(b)*10] for a,b in zip(voiced,voiced[1:]) if b-a>101]
    form=submit_frames(movie)
    a,b=max(gaps['0.008'],key=lambda pair:pair[1]-pair[0])
    submit=1000*form['transcript_updated']['seconds']
    media=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries',
        'stream=codec_type,duration,start_time,width,height,r_frame_rate:format=duration,start_time',
        '-of','json',str(movie)]))
    assert all(float(x['start_time'])==0 for x in media['streams'])
    data=dict(build=build,recording_s=float(media['format']['duration']),streams=media['streams'],
              decoded_audio_s=round(len(samples)/16000,3),rms10ms_gaps_over_1s_ms=gaps,
              form=form,low_ms=b-a,before_submit_ms=round(submit-a),submit_to_sound_ms=round(b-submit))
    data['turns']=[dict(revision=e['revision'],sequence=e.get('sequence'),event=e['event'],
                         server=local(e['at']),model_calls=e.get('model_calls'),count=e.get('segment_count'))
                   for e in events if e['event'] in ('user','direction')]
    clips=[]
    for e in events:
        if e['event']!='segment':continue
        n=e['sequence']
        file=session/f'{n:04d}.mp4'
        clip=dict(seq=n,revision=e['revision'],index=e['segment_index'],final=e['final_segment'],
                  generated_at=local(next(x['at'] for x in events if x['event']=='generating' and x['sequence']==n)),
                  published=local(e['at']),bytes=file.stat().st_size,frames=e['frames'],
                  render_ms=round(e['render_s']*1000),total_ms=round(e['total_s']*1000),
                  alignment=match(samples,file))
        clips.append(clip)
    assert [c['seq'] for c in clips if 'movie_zero_ms' in c['alignment']]==list(range(7,15))
    data['clips']=clips
    # Native media clocks continue well after the 'playing' notification.
    # Only fit advancing clocks on the native route. Stream timestamps for
    # sequence 2 are absolute and above 4.95, outside this window.
    clocks={}
    offsets=[]
    for clip in clips:
        n=clip['seq']
        if n!=2 and n<7:continue
        ticks=[m['at_ms']-1000*m['t'] for m in marks if m.get('sequence')==n and
               m.get('media_event')=='timeupdate' and .3<m['t']<4.4 and not m['paused']]
        origin=median(ticks)
        start=max(m['at_ms'] for m in marks if m.get('sequence')==n and m['name']=='clip_start')
        alignment=clip['alignment']
        row=dict(seq=n,points=len(ticks),zero_ms=origin,playing_ms=start,
                 estimated_first_ms=origin+alignment['source_first_ms'],
                 estimated_last_ms=origin+alignment['source_last_ms'])
        if 'movie_zero_ms' in alignment:
            row['offset_ms']=round(origin-alignment['movie_zero_ms'],1)
            offsets.append(row['offset_ms'])
        clocks[n]=row
    offset=median(offsets)
    assert len(offsets)==8 and max(offsets)-min(offsets)<10
    data['mobile_clock']=dict(method='median(timeupdate.at_ms - mediaTime*1000), native 0.3 to 4.4 s',
                              rows=list(clocks.values()),phone_minus_movie_ms=offset,
                              spread_ms=round(max(offsets)-min(offsets),1))
    def instant(name,n=None):
        return next(m['at_ms'] for m in marks if m['name']==name and
                    (n is None or m.get('sequence')==n))
    settings=next(m['at_ms'] for m in marks if m.get('event')=='settings' and
                  m.get('event_revision')==clips[9]['revision'])
    pts=[submit+offset,settings,instant('preparing',10),instant('speech_download',10),
         clocks[10]['playing_ms'],clocks[10]['zero_ms'],clocks[10]['estimated_first_ms']]
    names=['submit_to_settings','settings_to_preparing','preparing_to_downloaded',
           'downloaded_to_playing','playing_to_clock_zero','lead_to_voice']
    data['estimated_submit_split_ms']={k:round(v-u,1) for k,u,v in zip(names,pts,pts[1:])}
    data['native_handoffs_ms']=[]
    for i in range(11,19):
        prev=clocks[i-1]
        cur=clocks[i]
        finish=prev['zero_ms']+clips[i-2]['frames']*1000/24
        end=instant('speech_end',i-1)
        data['native_handoffs_ms'].append(dict(seq=i,previous_tail=round(finish-prev['estimated_last_ms']),
            preloaded_by=end-instant('speech_download',i),end_to_playing=cur['playing_ms']-end,
            clock_gap=round(cur['zero_ms']-finish),lead=cur['estimated_first_ms']-cur['zero_ms'],
            audible_gap=cur['estimated_first_ms']-prev['estimated_last_ms']))
    data['pipeline']=rows
    fields=('name','sequence','kind','revision','event','event_revision','at_ms','at_iso','rs','paused',
            'media_event','t','media_time','buffered','reason','source','completed','stream','headers_ms',
            'body_ms','bytes','route','error_code','final_segment')
    data['browser']=[{k:m[k] for k in fields if k in m} for m in marks if
        m['name'] in ('clip_start','preparing','speech_end','speech_download','first_frame','stream_fallback',
                      'event_received','enqueue_received','player_revision','revision_sync','player_error') or
        (m['name']=='media' and (m.get('sequence')==2 or
         m.get('media_event') in ('waiting','playing','ended','error')))]
    offsets=[]
    for m in marks:
        if m.get('name')=='event_received' and m.get('event')=='segment':
            e=next(e for e in events if e['event']=='segment' and e['sequence']==m['sequence'])
            offsets.append(dt.datetime.fromisoformat(m['at_iso']).timestamp()-e['at'])
    data['phone_wall_minus_server_at_event_ms']=[round(x*1000) for x in offsets]
    return data

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for name in ('movie','session','out'):parser.add_argument(name,type=Path)
    args=parser.parse_args()
    data=analyze(args.movie,args.session)
    args.out.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf8')
    print({k:data[k] for k in ('build','form','low_ms','before_submit_ms','submit_to_sound_ms')})
