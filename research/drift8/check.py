"""Check the complete run and comparison file without using the GPU."""
from diagnostics import *
from compare import segment_data
import re
def clean_headers():
    # Avoid a case-only collision with nose_Y in older frame caches on Windows.
    for f in out.glob('*.csv'):
        data=f.read_bytes()
        heading,sep,content=data.partition(b'\n')
        fixed=heading.replace(b',nose_x,',b',nose_tip_x,').replace(b',nose_y,',b',nose_tip_y,')
        if fixed!=heading:f.write_bytes(fixed+sep+content)
        keys=fixed.lower().split(b',')
        assert len(keys)==len(set(keys)),f
def checks(arms):
    clean_headers()
    for f in W.glob('*.csv'):
        keys=f.read_text('utf8').splitlines()[0].lower().split(',')
        assert len(keys)==len(set(keys)),f
    meta=audit()
    assert len({r['job_id'] for r in meta})==len(meta)
    all_logs=(W/'comfy.log').read_text('utf8',errors='replace').split('got prompt')
    queue=[]
    for m in meta:
        if m['arm']=='live':continue
        log=next(x for x in all_logs if 'Saved AV latent: '+m['latent_file'] in x)
        label=m['label']
        assert 'Native Guide window: 22 frames' in log
        assert '158 bypass adapters' in log and '50 int8 fc2 via merge' in log and 'is_injected=True' in log,label
        if m['latent_prefix']:assert 'Chaining from the previous render' in log and '7 tokens (~22 frames)' in log
        assert log.count('Prompt executed in')==log.count('Saved AV latent: ')==1
        elapsed=float(re.search(r'Prompt executed in ([0-9.]+)',log).group(1))
        assert abs(elapsed-m['seconds'])<2,(label,elapsed,m['seconds'])
        queue.append(dict(label=label,job_id=m['job_id'],guide_22=1,video_tokens_saved=m['saved_tokens'],
            latent_input_7=int(bool(m['parent_latent'])),bypass=158,merged=50,injected=1,
            execution_s=elapsed,
            idle=history(label)['live_before']['jobs_in_progress']==history(label)['live_before']['jobs_queued']==0))
    write('verified.csv',queue)
    seg=rows('segments.csv')
    for arm in arms:
        if arm=='live':continue
        assert len([r for r in meta if r['arm']==arm])==10
        assert len([r for r in seg if r['arm']==arm])==10
        assert len(get(arm+'_final'))==119+sum(r['net'] for r in meta if r['arm']==arm)
        for m in meta:
            if m['arm']!=arm:continue
            assert sha(video(m['label'],'join'))==m['published_sha']
            assert len(get(m['label']))==136 and len(get(m['label']+'_raw'))==124
    for s in seg:
        if int(s['box_n']):
            assert abs(float(s['E100_when_box'])-float(s['E_in'])-float(s['E_out']))<1e-5
    checks=[]
    for a in arms:
        ss=[s for s in rows('steps.csv') if s['arm']==a and s['view']=='edit' and s['window']=='12']
        expected=9 if a=='live' else 10
        assert len(ss)==2*expected
        p=get('live2')+sum([get('live'+str(i)) for i in range(3,12)],[]) if a=='live' else get(a+'_final')
        cut=119 if a=='live' else next(r['cut'] for r in meta if r['arm']==a)
        for k in ['E100','sigma','Y']:
            delta=avg(p[-12:])[k]-avg(p[cut-12:cut])[k]
            add=sum(float(s[k]) for s in ss)
            assert abs(delta-add)<1e-4
            checks.append(dict(arm=a,metric=k,expected=delta,measured=add,diff=delta-add))
    write('endpoint_checks.csv',checks)
    check_video(arms)
    print('OK',len(queue),'renders',len(seg),'segment entries')
def check_video(arms):
    from compare import segment_data
    clips=[segment_data(arm) for arm in arms]
    N=min(len(a) for a,_,_ in clips)
    video_path=W/'compare.mp4'
    stream=cv.VideoCapture(str(video_path))
    assert stream.get(7)==N and stream.get(5)==24 and stream.get(3)==16+336*len(arms) and stream.get(4)==864
    errors=[]
    for i in range(N):
        ok,img=stream.read()
        assert ok
        for j,(_,_,seq) in enumerate(clips):
            x=16+336*j
            b=next(seq)
            if i%24==0 or i==N-1:
                err=mae(img[134:646,x:x+320],b)
                errors.append(dict(arm=arms[j],frame=i,mae=err))
    assert not stream.read()[0]
    stream.release()
    write('video_check.csv',errors)
    assert max(r['mae'] for r in errors)<6
    save(W/'movie.json',dict(arms=arms,frames=N,fps=24,seconds=N/24,sha256=sha(video_path),
        sample_mae_max=max(r['mae'] for r in errors)))
if __name__=='__main__':checks(sys.argv[1:] or ['live','same','direct','ref'])
