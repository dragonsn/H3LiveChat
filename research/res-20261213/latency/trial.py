"""Local variant of bench.work. Preserve /health reasons when deliberately testing park or no preload."""
import bench as b
from bench import get,check,save,markers,base64,re,csv,io,time,threading
def work(c,board,job,folder,stderr,idx,child):
    import av
    h=get(c,'/health').json()
    check(child.poll() is None and h['ready'] and not h['jobs_in_progress'] and not h['jobs_queued'],'Not idle')
    anchor='data:image/png;base64,'+base64.b64encode(b.ANCHOR.read_bytes()).decode()
    wire=dict(job['wire'],refs=[anchor],first_frame=anchor)
    prefix=folder/f"{idx:02d}-{job['role']}"
    offset=stderr.stat().st_size
    samples=[board.sample()]
    done=threading.Event()
    def sample():
        while not done.wait(.05):samples.append(board.sample())
    thread=threading.Thread(target=sample,daemon=True)
    thread.start()
    start=time.perf_counter()
    try:
        r=c.post('/v1/videos',json=wire);r.raise_for_status();v=r.json()
        check(re.fullmatch(r'vid_[0-9a-zA-Z_]+',v['id']),'Unexpected job id')
        endpoint='/v1/videos/'+v['id']
        while v['status'] not in ('completed','failed','cancelled'):
            check(time.perf_counter()-start<180,'Job timed out')
            time.sleep(.02)
            v=get(c,endpoint).json()
        check(v['status']=='completed',str(v.get('error')))
        data=get(c,endpoint+'/content').content
        prefix.with_suffix('.mp4').write_bytes(data)
        client_s=time.perf_counter()-start
    finally:
        done.set();thread.join()
        samples.append(board.sample())
        with prefix.with_suffix('.csv').open('w',newline='') as f:
            w=csv.writer(f);w.writerow(('epoch','total_MiB','used_MiB','free_MiB','gpu_pct','mem_busy_pct'));w.writerows(samples)
    a=get(c,'/health').json()
    save(prefix.with_suffix('.json'),dict(job=v,before=h,after=a,http_submit_to_file_s=client_s))
    check(a['renders']==h['renders']+1,'Contaminated run')
    with stderr.open('rb') as f:
        f.seek(offset);section=f.read().decode('utf8','replace')
    m=markers(section)
    schedules=[line for line in section.splitlines() if line.startswith('schedule source=')]
    check(all(f" steps={wire['steps']} " in line and 'shift=6/3' in line for line in schedules),'Schedule mismatch')
    m['schedule_logged']=bool(schedules)
    with av.open(io.BytesIO(data)) as f:
        stream=f.streams.video[0]
        check(f'{stream.width}x{stream.height}'==wire['size'] and stream.frames==107 and v['frames']==107 and stream.average_rate==24 and bool(f.streams.audio),'Invalid video shape or audio')
    timing=v['tela']
    row=dict(size=wire['size'],role=job['role'],trial=idx,wall_s=timing['wall_ms']/1000,http_s=client_s,
        encode_ms=timing['encode_ms'],dit_ms=timing['dit_ms'],decode_ms=timing['decode_ms'],io_ms=timing['io_ms'],
        cache_hit=timing['cache_hit'],before_MiB=samples[0][2],peak_board_MiB=max(x[2] for x in samples),
        peak_delta_MiB=max(x[2] for x in samples)-samples[0][2],min_free_MiB=min(x[3] for x in samples),
        max_sample_interval_ms=round(max(b[0]-a0[0] for a0,b in zip(samples,samples[1:]))*1000,2),
        aux_evictions_delta=a['residency']['aux_evictions']-h['residency']['aux_evictions'],**m)
    row['plan_only_mib']=row.pop('peak_mib')
    return row
