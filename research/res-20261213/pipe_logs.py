"""Offline read of a fixed, append-only timeline prefix. Never import H3 or dial servers."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from statistics import median, quantiles

OUT = Path(__file__).resolve().parent
RUN = OUT.parents[1] / 'releases' / 'director-20261213-live' / 'runtime'
TIMELINE_BYTES = 704287
DIGEST = 'fa68e6ee1e42f69586cc03867272c72e1fe2f0df8d4b281c51b14f795310574c'
START = datetime.fromisoformat('2026-12-13T06:02:23.628383+08:00').timestamp()
END = datetime.fromisoformat('2026-12-13T06:35:00+08:00').timestamp()
CST = timezone(timedelta(hours=8))


def at(t):
    return datetime.fromtimestamp(t, CST).isoformat(timespec='seconds')


def read_prefix():
    with (RUN / 'pipeline_timeline.jsonl').open('rb') as f:
        buf = f.read(TIMELINE_BYTES)
    assert hashlib.sha256(buf).hexdigest() == DIGEST, 'timeline prefix changed'
    return [dict(row=i, **json.loads(b)) for i, b in enumerate(buf.splitlines(), 1)]


def match_events(timeline):
    """Join on the session, revision and sequence. Retain IDs only in memory."""
    stages = defaultdict(dict)
    turns = {}
    counters = Counter()
    telemetry = Counter()
    browser = defaultdict(list)
    keys = ('session', 'revision', 'sequence')
    for row in timeline:
        if 'sequence' in row:
            event = stages[tuple(row[k] for k in keys)]
            assert row['stage'] not in event
            event[row['stage']] = row
        if row['stage'] == 'llm_total':
            turns[row['session'], row['revision']] = row
    for sid in sorted({k[0] for k in stages}):
        with (RUN / sid / 'events.jsonl').open(encoding='utf-8') as f:
            for line in f:
                if not line.endswith('\n'):
                    break
                event = json.loads(line)
                if event['at'] > END:
                    continue
                kind = event['event']
                counters[kind] += 1
                if kind == 'browser':
                    for i in event['items']:
                        telemetry[i['name']] += 1
                        if i['name'] == 'media' and i.get('media_event') == 'playing' and i.get('sequence'):
                            telemetry['playing_' + i['route']] += 1
                        if i.get('sequence'):
                            browser[sid, i['sequence']].append(i)
                if kind in ('segment', 'quality_diagnostic'):
                    group = stages[sid, event['revision'], event['sequence']]
                    assert kind not in group
                    group[kind] = event
    assert len(stages) == counters['segment'] == counters['quality_diagnostic'] == 116
    return stages, turns, counters, telemetry, browser


def interval(a, b):
    return max(0.0, min(a['end'], b['end']) - max(a['start'], b['start']))


def measure():
    timeline = read_prefix()
    stages, turns, counters, telemetry, browser = match_events(timeline)
    healths = []
    rows = []
    handles = {}
    idle = [i for i in timeline if i['stage'] == 'idle_candidate']
    for (sid, rev, seq), group in sorted(stages.items(), key=lambda pair:pair[1]['tela_http_total']['row']):
        e = group['segment']
        h = group['tela_http_total']
        llm = turns[sid, rev]
        q = group['quality_diagnostic']
        tel = h['tela']
        assert e['tela'] == tel and q['blocking'] is False
        assert e['role'] == 'head' and e['final_segment'] and e['window_count'] == 1
        assert e['attempts'] == 1
        stem = RUN / sid / f'{seq:04d}'
        request = json.loads(stem.with_suffix('.attempt0.h3.request.json').read_bytes())
        render = json.loads(stem.with_suffix('.quality.json').read_bytes())[0]['render']
        queue = render['queue_observation']
        assert render['job']['status'] == 'completed' and render['job']['tela'] == tel
        assert request['cfg'] == 1 and request['sampler'] == 'euler_ancestral' and request['audio'] == 'generate'
        assert request['size'] == '320x512' and 'window_frames' not in request
        assert (request['steps'], request['frames'], e['native_frames']) in [(3,100,107), (4,124,124)]
        assert e['frames'] == request['frames']
        front, back = e['health_before'], e['health_after']
        healths.extend([front,back])
        marks = browser[sid, seq]
        enqueues = [i for i in marks if i['name']=='enqueue_received' and i['item_revision']==rev]
        frames = [i for i in marks if i['name']=='first_frame']
        frame_delta = None
        if len(frames) == len(enqueues) == 1:
            # Require same tab time origin to within a few milliseconds.
            f, en = frames[0], enqueues[0]
            dt = f['at_ms'] - en['at_ms']
            wall = (datetime.fromisoformat(f['at_iso']) - datetime.fromisoformat(en['at_iso'])).total_seconds()*1000
            if 0 <= dt and abs(wall - dt) < 3:
                frame_delta = dt
        def ms(name):
            return 1000 * group[name]['duration_s']
        def both(a,b):
            return interval(group[a], group[b])*1000
        anchor, trans, audio = (group[k] for k in ('anchor_decode','publish_transcode','audio_presence_check'))
        record = dict(
            timeline_line=h['row'], current=int(llm['start'] >= START),
            steps=request['steps'], frames=e['frames'], native_frames=e['native_frames'], conditioning=e['continuity'],
            llm_ms=llm['duration_s']*1000, idle_llm_overlap_ms=sum(interval(llm,i)*1000 for i in idle),
            app_queue_ms=ms('app_gpu_queue'), prompt_ms=ms('h3_prompt_assembly'),
            health_wait_ms=render['timing']['ready_wait_s']*1000,
            tela_queue_low_ms=queue['lower_bound_s']*1000, tela_queue_high_ms=queue['upper_bound_s']*1000,
            http_ms=ms('tela_http_total'), job_active_ms=ms('tela_job_active'),
            http_minus_wall_ms=ms('tela_http_total')-tel['wall_ms'],
            **{k:tel[k] for k in ['encode_ms','dit_ms','decode_ms','io_ms','wall_ms','cache_hit']},
            anchor_ms=ms('anchor_decode'), transcode_ms=ms('publish_transcode'), audio_ms=ms('audio_presence_check'),
            audio_transcode_overlap_ms=both('audio_presence_check','publish_transcode'),
            post_http_ms=(e['segment_ready_at']-h['end'])*1000,
            per_segment_ms=e['total_s']*1000, request_ready_ms=e['request_latency_s']*1000,
            duration_ms=e['duration']*1000, above_duration_ms=(e['total_s']-e['duration'])*1000,
            native_onset_ms=e['audio_onset_s']*1000,
            enqueue_to_frame_ms=frame_delta, qc_ms=ms('visual_qc'), asr_ms=ms('asr_total'),
            diagnostic_overlap_ms=both('visual_qc','asr_total'),
            asr_exact=q['asr']['exact'], static_flag=int(q['quality']['max_near_static_s']>=2),
            frame_jump=int(q['quality']['frame_diff_peak']>.06),
            pre_free_mb=front['vram_free_mb'], post_free_mb=back['vram_free_mb'],
            delta_renders=back['renders']-front['renders'],
            delta_evictions=back['residency']['aux_evictions']-front['residency']['aux_evictions'],
        )
        assert anchor['end'] <= min(trans['start'],audio['start']) + 0.001
        rows.append({k:round(v,5) if type(v)==float else v for k,v in record.items()})
        handles[h['row']] = stem.with_suffix('.attempt0.h3.mp4')
    counts = {
        'timeline_prefix_sha256':DIGEST, 'timeline_bytes':TIMELINE_BYTES,
        'first_start':at(min(i['start'] for i in timeline)), 'last_end':at(max(i['end'] for i in timeline)),
        'current_start':at(START), 'stage_n':Counter(i['stage'] for i in timeline),
        'events_n_in_render_sessions':{k:counters[k] for k in ('segment','quality_diagnostic','error','user')},
        'idle_during_api_flag':sum(i['api_window'] for i in idle),
        'browser_n':{k:telemetry[k] for k in ('first_frame','first_sound','playing_direct','playing_webaudio','enqueue_received')},
        'health_n':len(healths),
        'health_values':{k:Counter(str(h[k]) for h in healths) for k in ('version','gpu','vram_total_mb','vram_free_mb','jobs_in_progress','jobs_queued')},
        'residency_values':{k:Counter(str(h['residency'][k]) for h in healths) for k in ('aux_tier','aux_evictions','host_resident_bytes','heap_parks','degraded_reason','spill_bytes')},
        'groups':{},
    }
    current=[r for r in rows if r['current']]
    for label,subset in [('all',rows),('current',current),
                         ('current_reference',[r for r in current if r['conditioning']=='reference']),
                         ('current_text',[r for r in current if r['conditioning']=='text_to_video'])]:
        for steps in (3,4):
            g = [r for r in subset if r['steps']==steps]
            if not g:
                continue
            summary = counts['groups'][f'{label}_{steps}step'] = dict(
                n=len(g), conditioning=Counter(i['conditioning'] for i in g),
                asr=Counter(str(i['asr_exact']) for i in g), cache_hits=sum(i['cache_hit'] for i in g),
                static=sum(i['static_flag'] for i in g), jumps=sum(i['frame_jump'] for i in g),
                slower_than_playout=sum(i['above_duration_ms']>0 for i in g),
                delta_renders=Counter(i['delta_renders'] for i in g),
            )
            for k in [k for k in g[0] if k.endswith('_ms')]:
                v = [i[k] for i in g if i[k] is not None]
                if len(v)>1:
                    summary[k] = dict(n=len(v),positive=sum(x>0 for x in v),p50=round(median(v),4),
                                      p90=round(quantiles(v,n=10,method='inclusive')[8],4),maximum=max(v))
    return rows,counts,handles


if __name__ == '__main__':
    rows, counts, _ = measure()
    with (OUT/'pipe_segments.csv').open('w', encoding='utf8', newline='') as f:
        writer=csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    (OUT/'pipe_summary.json').write_text(json.dumps(counts,indent=2,ensure_ascii=False)+'\n', encoding='utf8')
    print('Rows',len(rows),'health',counts['health_n'])
