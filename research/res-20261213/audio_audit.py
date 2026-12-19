"""Measure actual AAC in the published files, without video decode, playback or export of PCM."""
from pipe_logs import OUT, RUN, START, read_prefix, match_events
import statistics as st, csv, json, av, numpy as np

def measure_track(file):
    frames=[]
    with av.open(str(file)) as f:
        a=f.streams.audio[0]
        a.thread_count=1
        assert a.start_time==0
        res=av.AudioResampler(format='flt',layout='mono',rate=16000)
        for packet in f.decode(a):
            frames.extend(res.resample(packet))
        frames.extend(res.resample(None))
        duration=a.duration*a.time_base
    x=np.concatenate([v.to_ndarray().reshape(-1) for v in frames])[:int(16000*duration)]
    energy=np.sqrt(np.mean(x[:len(x)//160*160].reshape(-1,160)**2,axis=1))
    active=np.flatnonzero(energy>max(.008,.05*energy.max()))
    quiet=np.flatnonzero(energy>.004)
    if not len(active) or not len(quiet):return None,None,None
    return int(active[0])*10,int(quiet[0])*10,(len(energy)-1-int(active[-1]))*10
def summarize(rows):
    summary={'n':len(rows)}
    for k in [x for x in rows[0] if x.endswith('_ms')]:
        nums=[r[k] for r in rows if r[k] is not None]
        if len(nums)>1:summary[k]={'n':len(nums),'p50':round(st.median(nums),2),'p90':round(st.quantiles(nums,n=10,method='inclusive')[8],2),'max':max(nums),'min':min(nums)}
    return summary
def main():
    stages,turns,_,__,browser=match_events(read_prefix())
    rows=[]
    for (sid,rev,seq),group in stages.items():
        if turns[sid,rev]['start']<START:continue
        e=group['segment']
        playing=[i for i in browser[sid,seq] if i.get('media_event')=='playing' and i.get('route')=='direct']
        enq=[i for i in browser[sid,seq] if i['name']=='enqueue_received' and i['item_revision']==rev]
        frame=[i for i in browser[sid,seq] if i['name']=='first_frame']
        lead,quiet,tail=measure_track(RUN/sid/f'{seq:04d}.mp4')
        assert lead is not None and e['final_segment'] and not e['outfit_only']
        offset=entry=draw=meta=None
        if len(playing)==len(enq)==1 and playing[0]['at_ms']>=enq[0]['at_ms']:
            entry=playing[0]['at_ms']-enq[0]['at_ms']
            offset=round(playing[0]['t']*1000)
            md=[i for i in browser[sid,seq] if i.get('media_event')=='loadedmetadata' and enq[0]['at_ms']<=i['at_ms']<=playing[0]['at_ms']]
            if len(md)==1:meta=md[0]['at_ms']-enq[0]['at_ms']
            if len(frame)==1:draw=frame[0]['at_ms']-playing[0]['at_ms']
        theoretical=round(max(0,min(2500,1000*e['quiet_lead_s']*e['frames']/e['native_frames']-180)))
        rows.append(dict(timeline_line=group['tela_http_total']['row'],frames=e['frames'],
              published_onset_ms=lead,published_quiet_lead_ms=quiet,published_trailing_ms=tail,
              target_seek_ms=theoretical,observed_start_position_ms=offset,
              lead_after_playing_position_ms=None if offset is None else lead-offset,
              enqueue_to_metadata_ms=meta,enqueue_to_playing_ms=entry,
              playing_to_frame_ms=draw,possible_trim_with_180ms_preroll_ms=max(0,min(2500,quiet-180))))
    rows.sort(key=lambda r:r['timeline_line'])
    with (OUT/'audio_audit.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
    out={n:summarize([x for x in rows if x['frames']==n]) for n in (100,124)}
    (OUT/'audio_summary.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf8')
    for n in out:print(n,out[n])
if __name__=='__main__':main()
