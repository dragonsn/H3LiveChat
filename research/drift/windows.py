"""Compare non-overlapping centres of the historical 3-window outputs. Do not run the render harness."""
from measure import *
def measure():
    rows=[]
    for folder in ['controlled','controlled-fixed-camera']:
        root=Path('evidence/latent-ab')/folder
        j=read(root/'ab.json')
        latent=read(root/'latent.request.json')
        for arm in ['latent','pixel']:
            data=j[arm]
            for win in range(3):
                key='latent' if arm=='latent' else f'pixel-{win+1}'
                q=read(root/(key+'.request.json'))
                for k in ('seed','size','refs','steps','sampler','cfg'):
                    assert q[k]==latent[k]
                if arm=='pixel':assert q['prompt'].strip()==latent['prompt'].split('||')[win].strip()
                cap=c.VideoCapture(str(root/(key+'.mp4')),c.CAP_FFMPEG,[c.CAP_PROP_N_THREADS,1])
                start=win*102 if arm=='latent' else 0
                times=set(start+np.rint(np.linspace(22,101,11)).astype(int))
                frames=[]
                for i in range(max(times)+1):
                    ok,a=cap.read()
                    assert ok
                    if i in times:frames.append({**global_m(a),**face(a)})
                cap.release()
                r=dict(folder=folder,arm=arm,window=win+1,valid=sum('F'in x for x in frames),total_s=data['total_s'],
                    decodes=data['video_vae_decodes'],feedback=data['decoded_frame_feedback_encodes'],
                    peak1=data['seams'][0]['peak_mae'],peak2=data['seams'][1]['peak_mae'])
                for k in ['Y','C','RG','BG','H','eyes','F','Fn','FC','HG','HL']:
                    vals=[x[k] for x in frames if k in x]
                    if len(vals)>=6:r[k]=np.mean(vals) if k in ['Y','C','RG','BG','H'] else np.median(vals)
                rows.append(r)
    write('windows.csv',rows)
if __name__=='__main__':measure()
