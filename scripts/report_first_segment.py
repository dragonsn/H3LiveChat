import json,subprocess
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/first-segment'
def main():
    report={}
    for kind in ['typed','mic']:
        data=json.loads((E/f'{kind}.json').read_text('utf-8'));marks=data['diagnostics']['marks']
        start=next(m['at_ms'] for m in marks if m['name']==('input_submit' if kind=='typed' else 'speech_end'))
        timing=[{**m,'relative_s':(m['at_ms']-start)/1000} for m in marks if m['name'] in ['segment_received','first_frame','first_sound']]
        segments=[{k:e.get(k) for k in ['sequence','frames','role','request_latency_s','quality_policy','cross_chunk_continuity']} for e in data['session']['events'] if e['event']=='segment']
        p=ROOT/'evidence'/f'first-segment-{kind}.webm'
        r=subprocess.run(['ffmpeg','-v','error','-i',str(p),'-vf','crop=768:512:0:0,scale=128:80','-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],capture_output=True,check=True)
        frames=np.frombuffer(r.stdout,np.uint8).reshape(-1,80,128,3)
        pts=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time','-of','json',str(p)]))['frames']
        times=[float(f['best_effort_timestamp_time']) for f in pts];assert len(times)==len(frames)
        dif=np.abs(frames[1:].astype(np.float32)-frames[:-1]).mean(axis=(1,2,3))/255
        still=times[0];longest=0
        for t,d in zip(times[1:],dif):
            if d>.0004:still=t
            longest=max(longest,t-still)
        report[kind]={'time_origin':'typed submit' if kind=='typed' else 'last captured 100ms block RMS > 0.008',
            'browser_marks':timing,'server_timeline':segments,'max_near_static_recording_s':longest,
            'max_near_static_browser_s':data['max_static_s'],'recording_frames':len(frames),'recording_duration_s':times[-1]-times[0],
            'frame_check':'Actual WebM PTS, character area only; RGB MAE at 128x80 <=0.0004',
            'ffmpeg_timestamp_warnings':r.stderr.decode(errors='replace'),'errors':data['errors'],
            'microphone':data['microphone'],'audio_measurement':data['audio_measurement']}
    (E/'timelines.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:{'timeline':[(m['name'],m.get('sequence'),round(m['relative_s'],3)) for m in v['browser_marks']],
                         'static':v['max_near_static_recording_s'],'duration':v['recording_duration_s']} for k,v in report.items()},ensure_ascii=False))
if __name__=='__main__':main()
