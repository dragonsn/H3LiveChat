"""Export measured scheduling tables and Gantt PNGs; no inferred CUDA phases."""
import json,statistics
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'evidence/pipeline'

def read(p):return json.loads(p.read_text('utf-8'))
def lines(p):return [json.loads(l) for l in p.read_text('utf-8').splitlines() if l]
def percent(a,p):return float(np.percentile(a,p)) if a else None
def measured(a):return {'n':len(a),'p50':percent(a,50),'p95':percent(a,95),'max':max(a) if a else None}

def main():
 out=BASE/'08-browser-isolated';runs=read(out/'results.json');timeline=lines(out/'pipeline_timeline.jsonl')
 dmon=[]
 for row in lines(out/'nvidia-smi-dmon.jsonl'):
  cells=row['line'].split()
  if cells and not cells[0].startswith('#'):
   dmon.append({'at':row['at'],'sm':int(cells[4]),'power_w':int(cells[1])})
 metrics=[]
 for r in runs:
  heads=[];sounds=[];gaps=[];overlaps=[];cpu_overlaps=[];seqs=[]
  spans=[s for s in timeline if s.get('session')==r['session']]
  marks=read(out/f"run-{r['run']}"/'browser-marks.json')
  events=read(out/f"run-{r['run']}"/'events.json')
  turn_table=[]
  for turn in r['turns']:
   ss=turn['segments'];first=ss[0]['sequence'] if ss else None
   first_frame=next((m['epoch'] for m in marks if m['name']=='first_frame' and m.get('sequence')==first),None)
   first_sound=next((m['epoch'] for m in marks if m['name']=='first_sound' and m.get('sequence')==first),None)
   if first_frame:heads.append(first_frame-turn['sent'])
   if first_sound:sounds.append(first_sound-turn['sent'])
   prev_end=None
   for seg in ss:
    seq=seg['sequence'];start=next((m['epoch'] for m in marks if m['name']=='first_frame' and m.get('sequence')==seq),None)
    end=next((m['epoch'] for m in marks if m['name']=='speech_end' and m.get('sequence')==seq),None)
    if prev_end and start:gaps.append(max(0,start-prev_end))
    prev_end=end
    seqs.append({'sequence':seq,'ready':seg['segment_ready_at'],'first_frame':start,'end':end})
   a=next((s for s in spans if s['stage']=='llm_http_generation' and s.get('revision')==turn['revision']),None)
   b=next((s for s in spans if s['stage']=='director_parse' and s.get('revision')==turn['revision']),None)
   if a and b:overlaps.append(max(0,min(a['end'],b['end'])-max(a['start'],b['start'])))
   turn_table.append({'revision':turn['revision'],'sent':turn['sent'],'first_frame':first_frame,'first_sound':first_sound,'end':turn['end']})
  jobs=[s for s in spans if s['stage']=='tela_job_active']
  pubs=[s for s in spans if s['stage']=='publish_transcode']
  for pub in pubs:
   following=next((j for j in jobs if j.get('revision')==pub.get('revision') and j.get('sequence')==pub.get('sequence',0)+1),None)
   if following:cpu_overlaps.append({'sequence':pub['sequence'],'next_render_start':following['start'],'publish_end':pub['end'],'overlap_s':pub['end']-following['start'],'proven':following['start']<pub['end']})
  busy=[x['sm'] for x in dmon if any(s['start']<=x['at']<=s['end'] for s in jobs)]
  api=[s for s in spans if s['stage'] in ('llm_http_generation','director_parse')]
  excluding_api=[x['sm'] for x in dmon if r['start']<=x['at']<=r['end'] and not any(s['start']<=x['at']<=s['end'] for s in api)]
  work_windows=[(t['sent'],max(s['segment_ready_at'] for s in t['segments'])) for t in r['turns'] if t['segments']]
  pending=[x['sm'] for x in dmon if any(a<=x['at']<=b for a,b in work_windows) and not any(s['start']<=x['at']<=s['end'] for s in api)]
  boundaries=[m for m in marks if m['name']=='boundary' and m.get('state')=='speech']
  sounds_by_seq={m.get('sequence') for m in marks if m['name']=='first_sound'}
  # The lab callback spreads the video's event name over "media"; retain the
  # original recordings and recognize those existing event rows explicitly.
  unmuted={m.get('sequence') for m in marks if m['name'] in ('media','timeupdate','playing','ended','canplay') and not m.get('muted',True) and m.get('t',0)>.1}
  metric={'run':r['run'],'session':r['session'],'duration_s':r['duration_s'],'head_frame_s':measured(heads),'head_sound_s':measured(sounds),
    'within_reply_gap_s':measured(gaps),'api_overlap_s':overlaps,'publish_overlap':cpu_overlaps,
    'gpu_sm_mean_during_render_pct':statistics.mean(busy) if busy else None,'gpu_sm_mean_wall_excluding_api_pct':statistics.mean(excluding_api) if excluding_api else None,
    'gpu_sm_mean_work_pending_excluding_api_pct':statistics.mean(pending) if pending else None,
    'gpu_samples_render':len(busy),'gpu_measurement':'whole shared GPU, 1s dmon sampling; cannot attribute utilization solely to H3',
    'boundary_peak':max((b['peak_mae'] for b in boundaries),default=None),'boundaries':boundaries,'turn_timestamps':turn_table,'segments':seqs,
    'audible_segments':sorted(sounds_by_seq),'unmuted_advancing_segments':sorted(x for x in unmuted if x),'failures':r['failures'],
    'server_errors':[e for e in events if e['event']=='error'],'render_attempts':[e.get('attempt') for e in events if e['event']=='render_attempt']}
  metrics.append(metric)
  stages=['llm_http_generation','director_parse','tela_job_active','publish_transcode','asr_total','visual_qc','browser_playback']
  colors=['#268bd2','#6c71c4','#2aa198','#cb4b16','#d33682','#b58900','#859900']
  fig,axes=plt.subplots(2,1,figsize=(17,7),gridspec_kw={'height_ratios':[4,1]},sharex=True)
  for i,(stage,color) in enumerate(zip(stages,colors)):
   chunks=[(s['start']-r['start'],s['end']-s['start']) for s in spans if s['stage']==stage]
   axes[0].broken_barh(chunks,(i-.32,.64),facecolors=color)
  axes[0].set_yticks(range(len(stages)),stages);axes[0].invert_yaxis();axes[0].grid(axis='x',alpha=.2)
  axes[0].set_title(f"Run {r['run']}: real APIs + Tela + player, isolated backend (8870 not restarted)")
  samples=[x for x in dmon if r['start']<=x['at']<=r['end']]
  axes[1].plot([x['at']-r['start'] for x in samples],[x['sm'] for x in samples],color='#2aa198')
  axes[1].set_ylim(0,105);axes[1].set_ylabel('Shared GPU SM %');axes[1].set_xlabel('Seconds from first user message')
  axes[1].grid(alpha=.2);fig.tight_layout();fig.savefig(out/f"gantt-run-{r['run']}.png",dpi=160);plt.close(fig)
 (out/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2),'utf-8')
 # Matched input, seed, resolution and 124+226 frame windows; all samples kept.
 before=read(BASE/'00-baseline.json');after=read(BASE/'06-preflight-overlap/results.json')
 table=[]
 for label,rows in [('before',before),('after_scheduling',after)]:
  for i,r in enumerate(rows):
   ss=[e for e in r['events'] if e['event']=='segment']
   table.append({'version':label,'sample':i+1,'session':r['session'],'frames':[s['frames'] for s in ss],
    'head_ready_s':ss[0]['request_latency_s'],'continuation_ready_s':ss[-1]['request_latency_s'],'render_s':[s['render_s'] for s in ss],
    'note':'same input/seed43/512x320/4steps; first before sample cold; shared GPU load uncontrolled'})
 for r in runs:
  ss=r['turns'][0]['segments']
  table.append({'version':'final_isolated_browser_run','sample':r['run'],'session':r['session'],
    'frames':[s['frames'] for s in ss],'head_ready_s':ss[0]['request_latency_s'],
    'continuation_ready_s':ss[-1]['request_latency_s'],'render_s':[s['render_s'] for s in ss],
    'note':'same user input/seed43/512x320/4steps; new structured-history format, CPU partition, raw-tail continuation anchor; not a pure scheduling-only A/B'})
 (BASE/'before-after.json').write_text(json.dumps(table,ensure_ascii=False,indent=2),'utf-8')
 print(json.dumps([{k:m[k] for k in ['run','duration_s','head_frame_s','head_sound_s','within_reply_gap_s','gpu_sm_mean_during_render_pct','gpu_sm_mean_wall_excluding_api_pct','boundary_peak']} for m in metrics],ensure_ascii=False,indent=2))

if __name__=='__main__':main()
