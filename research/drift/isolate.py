"""Pure CPU controls using the recorded RGB anchors and historical videos only."""
from verify_links import DEST, MAIN, ROOT, av, cv, np, csv, save, read, base, delta, Path

def controls():
    rows=[]
    for x in csv.DictReader((DEST/'verified_links.csv').open()):
        a=cv.imread(str(ROOT/x['parent']/('%04d.tail.png'%int(x['prior']))))
        # In-memory format conversion only, no codec and no re-generation.
        frame=av.VideoFrame.from_ndarray(cv.cvtColor(a,cv.COLOR_BGR2RGB),format="rgb24")
        yuv=frame.reformat(format="yuv420p")
        variants={'rgb':frame.to_ndarray(format='bgr24'),
                  '420':yuv.to_ndarray(format='bgr24'),
                  'i420':cv.cvtColor(yuv.to_ndarray(),cv.COLOR_YUV2BGR_I420),
                  '444':frame.reformat(format="yuv444p").to_ndarray(format="bgr24")}
        r={k:x[k] for k in ['session','i','cut_Y','cut_RG','cut_R_G','cut_B_G']}
        for label,b in variants.items():
            r.update(delta(base(a),base(b),label+'_'))
            r[label+'_mae']=cv.norm(a,b,cv.NORM_L1)/a.size
        rows.append(r)
    save('conversion_controls.csv',rows)
    print('PyAV',av.__version__, 'swscale',av.library_versions.get('libswscale'))
    for g in [True,False]:
        sub=[r for r in rows if (r['session']==MAIN.name)==g]
        print('main',g,'n',len(sub))
        for k in ['Y','RG','R_G','B_G','mae']:
            print(k,[(l,round(float(np.median([float(r[l+'_'+k]) for r in sub])),6)) for l in ['cut','rgb','420','i420','444'] if l+'_'+k in sub[0]])

def read_small(path):
    with av.open(str(path)) as c:
        c.streams.video[0].thread_count=1
        return np.stack([cv.resize(f.to_ndarray(format='bgr24'),(128,80)) for f in c.decode(video=0)])

def profile(movie):
    return np.abs(np.diff(movie.astype(np.int16),axis=0)).mean(axis=(1,2,3))/255

def seams():
    rows=[]
    for folder in ['controlled','controlled-fixed-camera']:
        path=Path('evidence/latent-ab')/folder
        ab=read(path/'ab.json')
        # Same frame transition metric for xfade, real hard joins, and joint windows.
        hard=np.concatenate([read_small(path/f'pixel-{i}.mp4') for i in range(1,4)])
        for arm,data in [('hard',hard),('pixel',read_small(path/'pixel.mp4')),('latent',read_small(path/'latent.mp4'))]:
            assert len(data)==(372 if arm=='hard' else 328)
            dv=profile(data)
            for j in [1,2]:
                loc=j*(124 if arm=='hard' else 102)
                # 39 differences around either a hard boundary or the middle of a 22-frame overlap
                center=loc if arm=='hard' else loc+11
                zone=dv[center-20:center+19]
                if arm!='hard': assert abs(max(zone)-ab[arm]['seams'][j-1]['peak_mae'])<1e-6
                rows.append(dict(group=folder,arm=arm,seam=j,center=center,center_mae=dv[center-1],
                                 peak=max(zone),peak_at=center-19+int(np.argmax(zone)),median=np.median(zone)))
    save('seam_controls.csv',rows)

if __name__=='__main__':
    controls()
    seams()
