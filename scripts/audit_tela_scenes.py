"""Compact diagnostic evidence for the multi-turn recordings, without prompts or credentials."""
import hashlib
import json
import statistics
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'docs/tela-postprocess'

def read(path):
    return json.loads(path.read_bytes())

def lines(path):
    return [json.loads(r) for r in path.read_bytes().splitlines()]

def run(label):
    folder = ROOT/'qa-records/long-dialogue'/label
    browser = read(folder/'browser.json')
    sid = folder/'runtime'/browser['sid']
    events = lines(sid/'events.jsonl')
    idle = lines(folder/'runtime/h3idle/events.jsonl')
    def select(name):
        return [e for e in events if e['event']==name]
    def marks(name):
        return [e for e in browser['marks'] if e['name']==name]
    def digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()
    playback = read(folder/'evidence/playback.json')
    files = read(OUT/'files.json')['files']
    version, = [key for key in ('v1','v2','candidate') if all(digest(folder/f['name'])==f[key] for f in files)]
    segs = select('segment')
    turns = []
    for rev,(user,decision,play) in enumerate(zip(marks('input_submit'),select('direction'),select('playout')),1):
        assert decision['revision']==play['revision']==rev
        clips = [e for e in segs if e['revision']==rev]
        first = clips[0]
        n = first['sequence']
        timeline = read(sid/f'{n:04d}.quality.json')[-1]['render']
        status = timeline['queue_observation']['samples']
        onset = next(m for m in marks('first_sound') if m['sequence']==n)
        t0 = (browser['origin']+user['at_ms'])/1000
        changes = [dict(name=e['event'],dt_ms=round((e['at']-decision['at'])*1000,1),
                        **({'lead_s':e['lead_s']} if 'lead_s' in e else {}))
                   for e in idle if e['event'] in ('idle_wait_for_plan','idle_yielded','idle_render_start')
                   and t0-.01<=e['at']<=timeline['queue_observation']['samples'][0]['epoch']+.01]
        turns.append(dict(revision=rev,segments=len(clips),lead_s=play['lead_s'],reserve_s=play['wait_s'],
            first_sound_s=round((onset['at_ms']-user['at_ms'])/1000,3),parse_s=round(decision['parse_s'],3),
            first_segment=n,render_s=round(first['render_s'],3),
            gpu_wall_ms=timeline['job']['tela']['wall_ms'],
            publish_ms=round(1000*[s['duration_s'] for s in first['profile']['spans'] if s['stage']=='publish_transcode'][-1],2),
            queue=[dict(status=s['status'],offset_ms=round(s['offset_s']*1000,2)) for s in status],
            idle_relative_to_direction=changes))
    assert len(turns)==3 and len(marks('speech_end'))==len(segs)
    asr = [read(sid/('%04d.quality.json'%s['sequence']))[-1]['asr'] for s in segs]
    silent = [a for a in idle if a['event']=='idle_render_done']
    disabled = label=='soft-scenes-off'
    if disabled:
        assert not list(folder.rglob('*.soft.npz'))
        assert silent and not any('postprocess' in e for e in segs+silent)
        assert not any(e['event']=='idle_wait_for_plan' for e in idle)
        for e in silent:
            req = read(folder/'runtime/h3idle'/e['character']/(e['id']+'.request.json'))
            data = json.dumps([e['version'],e['parent'],req],sort_keys=True).encode()
            assert hashlib.sha256(b'h3-context-v1'+data).hexdigest()[:24]==e['id']
    ms = [1000*[s['duration_s'] for s in e['profile']['spans'] if s['stage']=='publish_transcode'][-1] for e in segs]
    results = dict(release=version,speech=len(segs),played=len(marks('speech_end')),
        idle=len(silent),postprocess_enabled=not disabled,legacy_keys_verified=len(silent) if disabled else None,
        median_publish_ms=round(statistics.median(ms),2),median_total_s=round(statistics.median(e['total_s'] for e in segs),3),
        duration_s=round(playback['duration_s'],3),fallback_s=round(playback['fallback_seconds'],3),
        max_static_s=playback['max_static_s'],dropped=max(s[4] or 0 for s in browser['samples']),
        ui_errors=[e['message'] for e in browser['errors']],backend_errors=len(select('error')),
        post_fallback=None if disabled else sum(1 for e in segs+silent if 'frames' not in e.get('postprocess',{})),
        asr_mismatch=sum(not x['exact'] for x in asr),asr_errors=sum(bool(x['diagnostic_error']) for x in asr),
        empty_audio=sum(bool(x['audio_empty']) for x in asr),turns=turns)
    print(label,{k:v for k,v in results.items() if k!='turns'})
    return results

if __name__=='__main__':
    data = {k:run(k) for k in sys.argv[1:]}
    (OUT/'timing.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n','utf8')
