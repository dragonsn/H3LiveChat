"""Summarize actual browser clocks and model usage; preserve failed thresholds."""
import json,os,statistics,shutil
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'evidence/unified-contract'
OUT=BASE/os.getenv('H3_BROWSER_LABEL','05-browser')
def read(p):return json.loads(p.read_text('utf-8'))
def lines(p):return [json.loads(x) for x in p.read_text('utf-8').splitlines() if x]

def main():
 from app import media
 runs=read(OUT/'results.json');timeline=lines(OUT/'pipeline_timeline.jsonl');rows=[];models=[];allgaps=[];seams=[]
 for r in runs:
  folder=OUT/f"run-{r['run']}";marks=read(folder/'browser-marks.json');events=read(folder/'events.json')
  spans=[s for s in timeline if s.get('session')==r['session']]
  for e in events:
   if e['event']=='unified_contract':
    for c in e['calls']:models.append({'run':r['run'],'input':e['input'],'provider':e['provider_url'],
      'model_calls':e['model_calls'],'degraded':e['degraded'],**c})
  previous=None;prevseq=None
  for turn in r['turns']:
   prev_end=None
   for seg in turn['segments']:
    seq=seg['sequence'];m=[x for x in marks if x.get('sequence')==seq]
    def event(name):return next((x['epoch'] for x in m if x['name']==name),None)
    frame,sound,end=event('first_frame'),event('first_sound'),event('speech_end')
    sound_mark=next((x for x in m if x['name']=='first_sound'),None)
    if sound_mark:
     assert sound_mark['rms']>.008 and 'analyser' in sound_mark['method']
    sound_delay=((sound_mark['perf']-turn['sent_perf_ms'])/1000 if 'sent_perf_ms' in turn else sound-turn['sent']) if sound_mark else None
    gap=max(0,frame-prev_end) if frame and prev_end else None
    if gap is not None:allgaps.append(gap)
    prev_end=end
    moving=[x for x in m if x['name']=='media' and not x.get('muted',True) and x.get('t',0)>.1]
    row={'run':r['run'],'sequence':seq,'sent_epoch':turn['sent'],'ready_epoch':seg['segment_ready_at'],
         'first_frame_epoch':frame,'first_sound_epoch':sound,'end_epoch':end,
         'first_frame_s':frame-turn['sent'] if frame else None,'first_sound_s':sound_delay,'frames':seg['frames'],
         'gap_from_previous_s':gap,'unmuted_advancing':len({x['t'] for x in moving})>1,
         'render_s':seg['render_s'],'tela':seg['tela'],'audio_onset_s':seg['audio_onset_s'],
         'vram_free_mb':seg['vram_free_mb'],'degraded_reason':seg['degraded_reason']}
    rows.append(row)
    frames=media.frames_from(ROOT/'runtime'/r['session']/f'{seq:04}.mp4')
    if previous is not None:
     # The join peak includes four decoded frames on either side, without
     # inventing an interpolated frame or excluding the actual cross-file edge.
     window=list(previous[-4:])+list(frames[:4])
     differences=[media.mae(a,b) for a,b in zip(window,window[1:])]
     seam={'run':r['run'],'from':prevseq,'to':seq,'cross_file_mae':media.mae(previous[-1],frames[0]),
           'peak_mae_8frame_window':max(differences),'frame_differences':differences}
     seams.append(seam)
     import cv2
     cv2.imwrite(str(folder/f'seam-{prevseq}-{seq}.jpg'),cv2.hconcat([previous[-1],frames[0]]))
    previous=frames;prevseq=seq
  stages=['unified_model','unified_json_repair','tela_job_active','publish_transcode','asr_total','visual_qc','browser_playback']
  colors=['#2463ad','#9b59b6','#1b9e77','#d95f02','#d3498b','#b59a00','#657e2b']
  fig,ax=plt.subplots(figsize=(13,5))
  for i,(stage,color) in enumerate(zip(stages,colors)):
   bars=[(s['start']-r['start'],s['end']-s['start']) for s in spans if s['stage']==stage]
   ax.broken_barh(bars,(i-.3,.6),facecolors=color)
   if stage=='unified_model':
    for s in spans:
     if s['stage']==stage:ax.text(s['start']-r['start'],i+.42,f"ONE request / {s['duration_s']:.3f}s",fontsize=9)
  ax.set_yticks(range(len(stages)),stages);ax.invert_yaxis();ax.grid(axis='x',alpha=.25)
  ax.set_xlabel('Seconds from user message');ax.set_title(f"Run {r['run']}: one model request, chained playback, 1 Mbps, isolated backend")
  fig.tight_layout();fig.savefig(OUT/f"gantt-run-{r['run']}.png",dpi=150);plt.close(fig)
 heads=[x for x in rows if x['sequence']==1]
 boundaries=[m for r in runs for m in read(OUT/f"run-{r['run']}"/'browser-marks.json') if m['name']=='boundary' and m.get('state')=='speech']
 summary={'scope':'new backend in-process plus real existing browser player; 8870 API not replaced',
   'network':{'downloadThroughput':125000,'uploadThroughput':62500,'latency':120},
   'heads':heads,'segments':rows,'model_calls':models,'gap_p50_s':statistics.median(allgaps),'gap_p95_s':float(np.percentile(allgaps,95)),
   'gap_max_s':max(allgaps),'seams':seams,'seam_peak':max(x['peak_mae_8frame_window'] for x in seams),
   'canvas_boundaries':boundaries,'canvas_boundary_peak':max((b['peak_mae'] for b in boundaries),default=None),
   'failures':[f for r in runs for f in r['failures']],
   'render_retries':sum(e.get('attempt',0)>0 for r in runs for e in read(OUT/f"run-{r['run']}"/'events.json') if e['event']=='render_attempt')}
 (OUT/'metrics.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf-8')
 print(json.dumps({'head_sound_s':[x['first_sound_s'] for x in heads], 'gap_p50_s':summary['gap_p50_s'],
       'gap_p95_s':summary['gap_p95_s'],'seam_peak':summary['seam_peak'],'unmuted_moving':sum(x['unmuted_advancing'] for x in rows),
       'segments':len(rows),'errors':summary['failures']},ensure_ascii=False))

if __name__=='__main__':main()
