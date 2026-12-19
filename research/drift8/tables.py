"""Native frame tables. Distinguish true edits, net new time and the last cumulative encode."""
from audit import *
def get(key):
    return [{k:float(v) if v else np.nan for k,v in a.items()} for a in rows(out/(key+'.csv'))]
def transfer():
    for n in range(3,12):
        p=W/'transfer'/f'I{n}.npy'
        if not p.exists():break
        target=out/f'post{n}.csv'
        if not target.exists():
            data=np.load(p)
            assert data.shape==(141,512,320,3)
            write(target,[dict(frame=i,**measure(b)) for i,b in enumerate(data)])
            print('post',n,flush=True)
def valid(r):
    return r.get('valid_frac',0)>=.99 and r.get('nose_valid',0)>=.99
def centered(r):
    return valid(r) and 80<=r['eye_x']<=240 and 64<=r['eye_px']<=106
def safe(rr):
    s=summary(rr)
    s['box_n']=count(rr,'box')
    s['E100_when_box']=avg([r for r in rr if np.isfinite(r.get('box',np.nan))]).get('E100',np.nan)
    for tag,selector in [('ok',valid),('center',centered)]:
        part=[r for r in rr if selector(r)]
        s[tag+'_n']=len(part)
        v=avg(part)
        for k in 'Y sigma E100 E_out skinY white240 nose_white fh_white nose_p99 fh_p99 R_B skinE100'.split():
            s[tag+'_'+k]=v.get(k,np.nan)
    return s
def stepdiff(tag,left,right,window,kind):
    a=avg(left);b=avg(right)
    dif={k:b[k]-a[k] for k in a if k in b}
    safe_a=avg([r for r in left if valid(r)])
    safe_b=avg([r for r in right if valid(r)])
    return dict(**tag,window=window,kind=kind,left_faces=count(left),right_faces=count(right),
        left_ok=sum(map(valid,left)),right_ok=sum(map(valid,right)),**dif,
        **{'ok_'+k:safe_b.get(k,np.nan)-safe_a.get(k,np.nan) for k in ['white240','nose_white','fh_white','R_B','skinY','nose_p99','fh_p99']})
def main():
    metadata=audit()
    groups={};seams=[];seg=[];timeline=[];stats=[];equal=[];col=[]
    def add(arm,step,rr,first,prev=None,kind='net'):
        tag=dict(arm=arm,step=step,view=kind,start=first,end=first+len(rr)-1)
        seg.append(dict(**tag,**safe(rr)))
        groups.setdefault((arm,kind),[]).append(rr)
        if prev is not None:
            for w in (1,12):
                seams.append(stepdiff(tag,prev[-w:],rr[:w],w,'seam'))
                seams.append(stepdiff(tag,rr[:w],rr[-w:],w,'inside'))
    for arm in ['live','same','ref','direct','post']:
        if arm=='post' and not (out/'post11.csv').exists():continue
        meta=[m for m in metadata if m['arm']==arm and m['step']>0]
        if arm=='post':
            meta=[dict(step=n-2,net=int(r['net']),replace=int(r['drop'])) for n,r in enumerate(rows('transfer_cuts.csv'),3)]
        if not meta:continue
        parent=get('live2');prev=parent;raw_prev=parent
        if arm=='live':add(arm,0,parent,-119)
        clock=0
        for m in meta:
            n=m['step'];net=m['net']
            if arm=='live':
                rr=get('live'+str(n+2));raw=get('live'+str(n+2)+'_raw')
                add(arm,n,rr,clock,prev,'edit')
            elif arm=='post':
                rr=get('post'+str(n+2))[-net:];raw=None
            else:
                key=arm+str(n)
                joined=get(key);raw=get(key+'_raw')[-net:]
                rr=joined[-net:]
                add(arm,n,joined[12:],m['cut']-119,joined[:12],'edit_full')
            assert len(rr)==net
            add(arm,n,rr,clock,prev)
            if raw:
                add(arm,n,raw,clock,raw_prev,'raw')
                raw_prev=raw
                paired=[(a,b) for a,b in zip(raw,rr) if valid(a) and valid(b)]
                a=avg(raw);b=avg(rr)
                v=avg([u for u,_ in paired]);z=avg([u for _,u in paired])
                col.append(dict(arm=arm,step=n,frames=len(rr),paired=len(paired),**{k:b[k]-a[k] for k in ['E100','Y','sigma']},
                    **{k:z.get(k,np.nan)-v.get(k,np.nan) for k in ['skinY','white240','nose_white','fh_white','nose_p99','fh_p99','R_B']}))
            prev=rr;clock+=net
        if arm in ('same','ref','direct') and len(meta)==10 and (out/(arm+'_final.csv')).exists():
            final=get(arm+'_final')
            assert len(final)==119+clock
            for i,m in enumerate(meta):
                cut=m['cut'];end=meta[i+1]['cut'] if i+1<len(meta) else len(final)
                add(arm,i+1,final[cut:end],cut-119,final[:cut],'edit')
                start=m['source_frames']
                add(arm,i+1,final[start:m['output_frames']],start-119,final[:start],'final')
    for (arm,view),gg in groups.items():
        if view not in ['net','final','raw']:continue
        allframes=sum(gg[1:] if (arm,view)==('live','net') else gg,[])
        for t in range(0,len(allframes),24):
            piece=allframes[t:t+24]
            timeline.append(dict(arm=arm,view=view,t=t//24,**safe(piece)))
        for label,start,end in [('early',0,96),('first_8.5s',0,204),('end_7x119',833-96,833),('end_40s',864,960),
            ('end_42.5s',924,1020),('all_40s',0,960),('all_42.5s',0,1020)]:
            if len(allframes)>=end:equal.append(dict(arm=arm,view=view,window=label,start=start,end=end-1,**safe(allframes[start:end])))
    for arm,view in groups:
        for window in [1,12]:
            for kind in ['seam','inside']:
                subset=[r for r in seams if (r['arm'],r['view'],r['window'],r['kind'])==(arm,view,window,kind)]
                if not subset:continue
                for k in ['E100','sigma','E_out','Y','skinY','white240','nose_white','fh_white','nose_p99','fh_p99','R_B','ok_white240','ok_nose_white']:
                    vals=np.array([r.get(k,np.nan) for r in subset])
                    vals=vals[np.isfinite(vals)]
                    stats.append(dict(arm=arm,view=view,window=window,kind=kind,metric=k,n=len(vals),expected=len(subset),positive=sum(vals>0),
                        total=sum(vals) if len(vals) else np.nan,mean=np.mean(vals) if len(vals) else np.nan,
                        mean_abs=np.mean(abs(vals)) if len(vals) else np.nan,median=np.median(vals) if len(vals) else np.nan))
    write('segments.csv',[r for r in seg if r['view']=='net'])
    write('views.csv',[r for r in seg if r['view']!='net'])
    write('steps.csv',seams);write('split.csv',stats)
    write('seconds.csv',timeline);write('equal.csv',equal);write('export_delta.csv',col)
    for r in seg:
        if r['view']=='net':print(r['arm'],r['step'],r['faces'],r['ok_n'],r['center_n'],*[round(r.get(k,np.nan),2) for k in ['Y','sigma','E100','E_out','white240','nose_white','ok_skinY','ok_white240','ok_nose_white']])
if __name__=='__main__':
    if 'transfer' in sys.argv:transfer()
    if 'scan' in sys.argv:scan()
    main()
