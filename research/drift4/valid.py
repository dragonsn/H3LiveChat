"""Cross-check the fixed drift3 regions for out-of-frame pixels and colour."""
from score_sato import *
def calc(b):
    fs=m.net.detect(b)[1]
    if fs is None:return dict(valid=0,rmse='',boundary='',coverage='',nose_cov='',visibleY='',visibleS='',median='',legacy='',p99='',warm='',strong='',pale='')
    f=max(fs,key=lambda f:f[2]*f[3]);src=f[4:14].reshape(5,2)
    a,z=src-src.mean(0),m.dst-m.dst.mean(0)
    u,v,w=np.linalg.svd(a.T@z)
    rot=(u@w)*v.sum()/(a*a).sum()
    xy=m.dst.mean(0)-src.mean(0)@rot
    tr=np.column_stack([rot.T,xy-[38,100]])
    # Warp a plane of ones with the same transformation as the skin crop.
    valid=cv.warpAffine(np.ones((512,320),'f'),tr,(200,280))>=.999
    mask=valid&m.skin
    near=cv.erode(valid.astype('uint8'),np.ones((21,21),'uint8'))>0
    crop=cv.warpAffine(b,tr,(200,280))
    y=cv.cvtColor(crop,cv.COLOR_BGR2GRAY).astype('f')
    sat=cv.cvtColor(crop,cv.COLOR_BGR2HSV)[:,:,1].astype('f')
    lo=m.blur(y,6)
    rel=100*(m.blur(y,.85)-lo)/(lo+1)
    nose=near&m.regions['nose']
    err=np.sqrt(((src@rot+xy-m.dst)**2).mean())
    coverage=valid[m.skin].mean()
    nn=near[m.regions['nose']].mean()
    p99=np.percentile(rel[nose],99) if nose.any() else np.nan
    vy=y[mask].mean();vs=sat[mask].mean()
    return dict(valid=1,rmse=err,boundary=int(f[0]<1 or f[0]+f[2]>=319),
                coverage=coverage,nose_cov=nn,visibleY=vy,visibleS=vs,median=np.median(y[mask]),
                legacy=y[m.skin].mean(),p99=p99,warm=int(vy<160 and vs>=75 and p99>30),
                strong=int(vy<160 and vs>=75 and p99>30 and nn>=.99 and coverage>=.99 and err<3.5),pale=100*(y[mask]>=240).mean())
def frames(p):
    cap=cv.VideoCapture(str(p))
    while True:
        ok,v=cap.read()
        if not ok:break
        yield v
    cap.release()
def evaluate(key,p):
    out=HERE/'quality';out.mkdir(exist_ok=True)
    path=out/(key+'.csv')
    if not path.exists():
        a=[dict(label=key,f=i,**calc(v)) for i,v in enumerate(frames(p))]
        m.write(path,a)
    rows=list(csv.DictReader(path.open()))
    a=[r for r in rows if r['valid']=='1']
    if not a:return dict(key=key,total=len(rows),detected=0)
    def col(k):return np.array([float(r[k]) for r in a])
    return dict(key=key,total=len(rows),detected=len(a),poor=(col('coverage')<.99).sum(),
        old_dark=(col('legacy')<160).sum(),visible_dark=(col('visibleY')<160).sum(),warm=col('warm').sum(),strong=col('strong').sum(),
        minCoverage=col('coverage').min(),minY=col('visibleY').min(),endY=col('visibleY')[-24:].mean(),
        endS=col('visibleS')[-24:].mean(),endNose=np.nanmean(col('p99')[-24:]),endWhite=col('pale')[-24:].mean())
if __name__=='__main__':
    rows=[]
    for key in sys.argv[1:]:
        if key.startswith('I'):paths={key:live(int(key[1:]),'.raw.mp4')}
        else:paths={key+'_'+kind:video(key,kind) for kind in ('raw','join')}
        for k,p in paths.items():
            row=evaluate(k,p);rows.append(row)
            print(k,*[f'{float(v):.2f}' for v in list(row.values())[1:]],flush=True)
    m.write(HERE/'quality/summary.csv',rows)

