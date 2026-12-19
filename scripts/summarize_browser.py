"""Report measured playback gaps, sound onset and service cost without hiding idle time."""
import csv,json,statistics,subprocess,wave
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence'
b=json.loads((E/'browser-acceptance.json').read_text(encoding='utf-8'));events=b['client_events'];server=b['server']['events']
speech=[e for e in events if e['type']=='clip_start' and e.get('kind')=='speech']
starts=[e for e in events if e['type']=='clip_start'];record_start=next(e for e in events if e['type']=='recording_start')['perf_ms']
for s in speech:
 following=next((e['perf_ms'] for e in starts if e['perf_ms']>s['perf_ms']),record_start+b['report']['duration_s']*1000)
 s['actual_played_s']=min(s['duration'],(following-s['perf_ms'])/1000)
gaps=[max(0,(c['perf_ms']-p['perf_ms'])/1000-p['actual_played_s']) for p,c in zip(speech,speech[1:])]
segments=[e for e in server if e['event']=='segment'];played={e['sequence'] for e in speech};segments=[s for s in segments if s['sequence'] in played]
submitted=next(e for e in events if e['type']=='submitted');record=next(e for e in events if e['type']=='recording_start')
sounds=[e for e in events if e['type']=='first_sound'];latencies={}
for kind in ['ack','speech']:
 x=next((e for e in sounds if e['kind']==kind),None)
 latencies[kind]=None if not x else (x['perf_ms']-submitted['perf_ms'])/1000+x.get('output_latency_s',0)
wav=E/'conversation-90s-audio.wav'
subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(E/'conversation-90s.webm'),'-vn','-ar','16000','-ac','1','-c:a','pcm_s16le',str(wav)],check=True)
with wave.open(str(wav),'rb') as w: sr=w.getframerate();samples=np.frombuffer(w.readframes(w.getnframes()),np.int16).astype(float)/32768
block=sr//100;energy=np.array([np.max(np.abs(samples[i:i+block])) for i in range(0,len(samples),block)])
offset=(submitted['perf_ms']-record['perf_ms'])/1000;first=np.flatnonzero((energy>.01)&(np.arange(len(energy))*.01>=offset))
actual_first=None if not len(first) else first[0]*.01-offset
rows=[]
for s in segments:rows.append({k:s.get(k) for k in ['sequence','character','duration','render_s','tts_s','qc_s','total_s','attempts','request_latency_s']})
with (E/'segment-timings.csv').open('w',newline='',encoding='utf-8-sig') as f:
 writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
summary={'recording_s':b['report']['duration_s'],'new_segments_started':len(speech),'new_segments_completed':sum(s['actual_played_s']>=s['duration']-.1 for s in speech),'actually_played_speech_video_s':sum(s['actual_played_s'] for s in speech),
 'first_sound_estimate_s':latencies,'recorded_pcm_first_sound_after_submit_s':actual_first,
 'speech_video_gap_median_s':statistics.median(gaps) if gaps else None,'speech_video_gap_max_s':max(gaps,default=None),
 'speech_video_gaps_s':gaps,'gap_definition':'next new speech clip start minus actual previous speech playback end; includes idle and intentional character switch',
 'service_rtf':sum(s['total_s'] for s in segments)/sum(s['duration'] for s in segments),
 'browser_max_near_static_s':b['report']['max_static_s'],'fallback_s':b['report']['fallback_seconds'],
 'same_character_boundary_peak_mae':max((x['peak_mae'] for x in b['report']['boundaries'] if x['from_character']==x['to_character']),default=None),
 'errors':[e for e in server if e['event']=='error'],'quality_retries':[e for e in server if e['event']=='quality_retry']}
(E/'browser-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(summary,ensure_ascii=False,indent=2))
