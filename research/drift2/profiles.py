"""Only gray values / numeric profiles. Work at native size. No frame exports."""
from audit import *
def both(q):
    with av.open(str(q)) as a:
        s=a.streams.video[0];s.thread_count=1
        return [gray(f.to_ndarray(format="bgr24")) for i,f in enumerate(a.decode(s)) if i==0 or i==s.frames-1]
def get_profiles(images,indices=False):
    # 20 samples, pixel centres at -9.5...9.5. Select on joint mean to avoid picking noise in one version.
    imgs=np.stack(images).astype('f')
    out=[];maps=[]
    for axis,t in enumerate((imgs,imgs.transpose(0,2,1))):
        y=t.mean(0);g=np.diff(y,axis=1)
        j,i=np.where((np.abs(g)>=22)&(np.abs(g)==cv.dilate(np.abs(g),np.ones((1,7),'uint8'))))
        ok=(i>=9)&(i<y.shape[1]-10)&(j>0)&(j<y.shape[0]-1)
        j,i=j[ok],i[ok]
        p=t[:,j[:,None],i[:,None]+np.arange(-9,11)]
        neg=g[j,i]<0;p[:,neg]=p[:,neg,::-1]
        avg=p.mean(0)
        # Left and right endpoints must be two flat plateaus. Limit secondary structure.
        ok=(np.ptp(avg[:,:4],axis=1)<=14)&(np.ptp(avg[:,-4:],axis=1)<=14)
        ok&=(np.max(np.abs(np.diff(avg,axis=1)[:,[3,4,5,6,12,13,14,15]]),axis=1)<24)
        for v in p:
            ok&=v[:,-4:].mean(1)-v[:,:4].mean(1)>=60
            ok&=(np.ptp(v[:,:4],axis=1)<=20)&(np.ptp(v[:,-4:],axis=1)<=20)
            ok&=v[:,11]>v[:,8]
        out.append(p[:,ok])
        if indices:
            grid=np.arange(imgs[0].size).reshape(imgs[0].shape)
            ix=(grid.T if axis else grid)[j[:,None],i[:,None]+np.arange(-9,11)]
            ix[neg]=ix[neg,::-1]
            maps.append(ix[ok])
    if indices:return np.concatenate(out,axis=1)[0],np.concatenate(maps)
    return np.concatenate(out,axis=1)
def analyze(p):
    left=p[:,:4].mean(1);right=p[:,-4:].mean(1);d=right-left
    under=np.maximum(0,left-p[:,4:10].min(1));over=np.maximum(0,p[:,10:16].max(1)-right)
    o=np.maximum(under,over)
    v=(p-left[:,None])/d[:,None]
    v[:,:4]=0;v[:,-4:]=1
    def cross(k):
        idx=1+np.argmax(v[:,1:]>=k,axis=1)
        a,b=v[np.arange(len(p)),idx-1],v[np.arange(len(p)),idx]
        return idx-1+(k-a)/(b-a)
    peak=np.diff(p,axis=1)[:,7:12].max(1)
    return dict(step=d,peak=peak,norm=peak/d,width=cross(.9)-cross(.1),over=over,under=under,O=o,halo=(o>=np.maximum(8,.05*d))*100,halo12=(o>=np.maximum(12,.08*d))*100)
def describe(profiles):
    a=analyze(profiles)
    return dict(N=len(profiles),**{k:np.mean(v) if k.startswith('halo') else np.median(v) for k,v in a.items()},p90=np.percentile(a['O'],90))
def cheek(im):
    # Scan right of face, look leftward from a steep rising edge, dark run below 32.
    a=im.astype('f');rows=[]
    for y in range(280,360):
        v=a[y];x=245+np.argmax(np.diff(v[245:286]))
        if v[x+1]-v[x]<65 or np.median(v[220:231])<140 or np.median(v[x+3:x+9])<150:continue
        w=np.where(v[x-4:x+1]<=32)[0]
        if not len(w):continue
        k=x-4+w[-1];i=j=k
        while i>220 and v[i-1]<=32:i-=1
        while j<290 and v[j+1]<=32:j+=1
        rows.append(dict(y=y,x=x,l=i,r=j,length=j-i+1,lo=v[i:j+1].mean(),left=np.median(v[220:231]),right=np.median(v[x+4:x+10]),swing=v[x+1]-v[x],excess=max(0,v[x+1:x+5].max()-np.median(v[x+5:x+11]))))
    return rows
def main():
    pp=cohort()
    stage=[];effects=[];scan=[];picks=[];fixed=[];lines=[]
    for meta,p in zip(csv.DictReader((D/'chain.csv').open()),pp):
        code={k:meta[k] for k in ['id','block','n']}
        req,raw,pub=files(p);source=parent(read(req))
        a=gray(cv.imread(str(source)))
        h,r=both(raw);q,b=both(pub)
        for name,y in [('input',a),('raw0',h),('raw123',r),('pub123',b)]:
            v=get_profiles([y])[0]
            if len(v):stage.append(dict(**code,pos=name,**describe(v)))
            if code['block']=='e08-0004' and int(code['n'])>0:
                scan.extend(dict(**code,pos=name,**row) for row in cheek(y))
                picks.append(dict(**code,pos=name,**{f'x{i}':a0 for i,a0 in enumerate(y[310,236:286],236)}))
        if int(code['n'])>0:
            for phase,pair in [('join',[a,h]),('publish',[r,b])]:
                pa,pb=get_profiles(pair);va,vb=analyze(pa),analyze(pb)
                x=dict(**code,phase=phase,N=len(pa))
                for k in va:
                    x[k]=np.mean(vb[k]-va[k])
                    x[k+'_b']=np.mean(va[k]);x[k+'_a']=np.mean(vb[k])
                x.update(halo_before=va['halo'].mean(),halo_after=vb['halo'].mean(),O_before=va['O'].mean(),O_after=vb['O'].mean(),peak_before=va['peak'].mean(),peak_after=vb['peak'].mean())
                effects.append(x)
            if int(code['n'])>=2:
                # Candidate publication-induced excursions at same wing & position. Compare to preceding raw and next raw.
                tri=get_profiles([prev,a,h])
                for polarity in [1,-1]:
                    m=tri if polarity==1 else -tri[:,:,::-1]
                    dev=m[:,:,10:16]-m[:,:,16:].mean(2)[:,:,None]
                    ij=np.arange(dev.shape[1]);j=dev[1].argmax(1)
                    rawex,pubex,headex=dev[:,ij,j]
                    sel=(pubex>=8)&(dev[0].max(1)<4)
                    for i in np.flatnonzero(sel):
                        fixed.append(dict(**code,side=polarity,pixel=j[i]+1,raw=rawex[i],pub=pubex[i],head=headex[i],head_near=dev[2,i,max(0,j[i]-1):j[i]+2].max(),step=m[1,i,-4:].mean()-m[1,i,:4].mean()))
                for name,im in [('prev',prev),('input',a),('head',h)]:
                    def hp(v):return v.astype('f')-cv.GaussianBlur(v.astype('f'),(7,7),1)
                    if name=='prev':base=hp(im)
                    if name=='input':err=hp(im)-base
                    if name=='head':
                        e=hp(im)-base;mask=grad(prev)>100
                        lines.append(dict(**code,beta=(err[mask]*e[mask]).sum()/(err[mask]**2).sum(),corr=np.corrcoef(err[mask],e[mask])[0,1],rms=np.sqrt((err[mask]**2).mean())))
        prev=r
    for name,rows in [('profiles',stage),('paired',effects),('cheek',scan),('scan310',picks),('excursions',fixed),('residual',lines)]:save(name+'.csv',rows)
if __name__=='__main__':main()
