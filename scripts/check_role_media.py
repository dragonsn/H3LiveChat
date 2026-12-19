"""Inspect the two browser runs against published files on the 8870 host."""
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'docs/role-switch'
RUN = ROOT/'releases/latent-20261214-live/runtime'


def check(path):
    data = json.loads(path.read_text('utf8'))
    folder = RUN/data['sid']
    events = [json.loads(line) for line in (folder/'events.jsonl').read_text('utf8').splitlines()]
    marks = data['marks']
    assert not data['errors']
    assert not any(x['name'] in ('backend_failure','player_error') for x in marks)
    clips = []
    for e in events:
        if e['event'] != 'segment':
            continue
        seq = e['sequence']
        streams = json.loads(subprocess.check_output([
            'ffprobe','-v','error','-show_entries','stream=codec_name,width,height,r_frame_rate,nb_frames',
            '-of','json',str(folder/f'{seq:04}.mp4')]))['streams']
        video = next(x for x in streams if x['codec_name']=='h264')
        assert (video['width'],video['height'],video['r_frame_rate']) == (320,512,'24/1')
        assert int(video['nb_frames'])==e['frames']
        assert any(x['codec_name']=='aac' for x in streams)
        assert not e.get('degraded_reason')
        times = {x['name']:x['at_ms'] for x in marks if x.get('sequence')==seq}
        assert {'first_frame','first_sound','speech_end'} <= times.keys()
        clip = {k:e[k] for k in ('revision','sequence','character','text','frames','handoff_input','degraded_reason')}
        clip.update(streams=streams,postprocess=e.get('postprocess'))
        if e['segment_index']>1:
            clip['previous_end_to_first_frame_ms']=round(times['first_frame']-previous_end,1)
            assert e['handoff_input']=='latent'
        previous_end = times['speech_end']
        qc=next((x for x in events if x['event']=='quality_diagnostic' and x['sequence']==seq),None)
        if qc:
            clip['quality_notes']=qc['quality']['reasons']
            clip['recognized']=qc['asr'].get('recognized')
            clip['detected_language']=qc['asr'].get('detected_language')
        print(data['sid'],seq,clip['character'],clip['handoff_input'],clip.get('quality_notes'),clip.get('previous_end_to_first_frame_ms'))
        clips.append(clip)
    assert clips
    return dict(session=data['sid'],clips=clips)


if __name__=='__main__':
    report=[check(p) for p in (OUT/'browser.json',OUT/'english/browser.json') if p.exists()]
    (OUT/'media.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
