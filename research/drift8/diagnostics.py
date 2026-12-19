"""Pair by elapsed frame, separate true edits from the net-time boundary."""
from tables import *
def mae(a,b):return np.mean(cv.absdiff(a,b))
def extract(p,start,end):
    return np.stack(list(frames(p,start,end)))
def video_latent(p):
    b=p.read_bytes();i=int.from_bytes(b[:8],'little')+8
    hdr=json.loads(b[8:i])['video']
    u,v=hdr['data_offsets']
    assert hdr['dtype']=='F32'
    return np.frombuffer(b[i+u:i+v],'<f4').reshape(24,-1,32,20)
def inspect_outputs(meta):
    traces=[]
    for arm in ['same','ref','direct']:
        for r in [u for u in meta if u['arm']==arm]:
            n=int(r['step']);k=r['label'];cut=int(r['cut']);drop=int(r['replace'])
            hist=history(k)
            inp=base/'input'/r['source'];pub=video(k,'join');raw=video(k,'raw')
            x=extract(inp,cut-1,cut+8)
            y=extract(raw,0,8)
            z=extract(pub,cut-1,cut+8)
            a=x[1:].reshape(-1,3).astype('d');b=y.reshape(-1,3).astype('d')
            gain=np.clip(a.std(0,ddof=1)/b.std(0,ddof=1),.5,2)
            ox=video_latent(base/'output/h3_latents'/r['latent_file'])[:,:7]
            parent=video_latent(tail(2) if n==1 else base/'output/h3_latents'/history(arm+str(n-1))['outputs']['355']['text'][0])[:,-7:]
            corr=np.corrcoef(parent.ravel(),ox.ravel())[0,1]
            diff=abs(ox-parent)
            traces.append(dict(arm=arm,step=n,source_cut=cut,replace=drop,gain_est=gain.mean(),R_est=gain[2],G_est=gain[1],B_est=gain[0],
                overlap_before=mae(x[1:],y),overlap_after=mae(x[1:],z[1:]),seam_before=mae(x[0],y[0]),seam_after=mae(z[0],z[1]),
                latent_corr=corr,latent_absmean=diff.mean(),latent_absmax=diff.max(),seconds=hist['seconds'],rtf=hist['seconds']*24/int(r['net'])))
    write('overlap.csv',traces)
def paired(meta):
    data=[]
    for arm in ['same','ref','direct','post']:
        for kind in ['net','final','raw']:
            if arm=='post' and kind!='net':continue
            ref=sum([get('live'+str(n)+('_raw' if kind=='raw' or arm=='post' else '')) for n in range(3,12)],[])
            if arm=='post':target=sum([get('post'+str(n))[22:] for n in range(3,12)],[])
            elif kind=='final':
                if not (out/(arm+'_final.csv')).exists():continue
                target=get(arm+'_final')[119:]
            else:target=sum([get(x['label']+('_raw' if kind=='raw' else ''))[-int(x['net']):] for x in meta if x['arm']==arm],[])
            N=min(len(ref),len(target))
            if not N:continue
            for window,start,end in [('first4',0,96),('first20',0,480),('second20',480,960),('last4_40',864,960),('common40',0,960),('all',0,N)]:
                if end>N:continue
                for subset,test in [('full',lambda x:True),('covered',valid),('centered',centered)]:
                    pairs=[(a,b) for a,b in zip(ref[start:end],target[start:end]) if test(a) and test(b)]
                    r=dict(arm=arm,view=kind,baseline='live_raw' if kind=='raw' or arm=='post' else 'live',window=window,subset=subset,start=start,end=end-1,pairs=len(pairs))
                    for k in ['E100','sigma','Y','E_out','skinY','white240','nose_white','fh_white','nose_p99','fh_p99','R_B','skinE100','eye_px']:
                        if subset=='full' and k not in ['E100','sigma','Y']:continue
                        dif=[b[k]-a[k] for a,b in pairs if k in a and k in b and np.isfinite(a[k]) and np.isfinite(b[k])]
                        r[k]=np.mean(dif) if dif else np.nan
                    data.append(r)
    write('paired.csv',data)
def controls(meta):
    a=[]
    for m in meta:
        if m['arm']!='live':continue
        n=int(m['step'])+2
        for kind,suffix in [('live',''),('live_raw','_raw')]:
            check=next(q for q in rows(D7/'segments.csv') if q['arm']==kind and q['n']==str(n))
            s=summary(get('live'+str(n)+suffix))
            worst=max(abs(float(s[k])-float(check[k])) for k in check if k not in ('arm','n'))
            assert worst<.00001
            spatial=next((q for q in rows(D7/'spatial.csv') if q['arm']==kind and q['n']==str(n)),None)
            if spatial:
                err=abs(float(spatial['E_out'])-s['E_out'])
                assert err<.00001
            a.append(dict(arm=kind,n=n,frames=s['frames'],max_drift7_error=worst,box_drift7_error=err if spatial else ''))
    write('agreement.csv',a)
def run_all():
    meta=rows('settings.csv')
    controls(meta);paired(meta);inspect_outputs(meta)
if __name__=='__main__':run_all()
