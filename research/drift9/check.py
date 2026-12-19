"""Audit controls, measure loss and sample background motion in the native video."""
from metrics import t, ROOT, OLD, RUNS, clip, history
from itertools import groupby
import numpy as np
import cv2 as cv
import csv

def aligned():
    names = {'live':'线上','ref8':'原 ref','lock':'A 末尾加锁','lockB':'B 开头加锁'}
    columns = {'E100':'强边 E100 (%)','sigma':'全图 σ','Y':'全图亮度','skinY':'皮肤亮度',
               'white240':'皮肤近白 (%)','nose_white':'鼻梁近白 (%)','nose_p99':'鼻部相对亮差 P99 (%)',
               'R_B':'皮肤 R−B','eye_x':'眼中点 X','eye_y':'眼中点 Y','eye_px':'眼距',
               'E100norm':'归一化强边 (%)','E_out':'框外强边占全图 (%)'}
    seq = {k:[] for k in names}
    for a in t.rows('timeline.csv'):
        if a['view']=='net':seq[a['arm']].append(a)
    result=[]
    for n in range(10):
        for arm,name in names.items():
            part = seq[arm][n*102:(n+1)*102]
            assert len(part)==102
            ids = sorted(set(int(a['step']) for a in part))
            src = '、'.join('I'+str(i+2) if arm=='live' else str(i) for i in ids)
            row = {'时间窗':n+1,'起秒':4.25*n,'止秒（不含）':4.25*(n+1),'分支':name,'净增段':src,'总帧':102}
            for key,title in [('ok','有效脸帧'),('center','构图合格帧'),('stable','相对起点稳定帧')]:
                row[title] = sum(int(a[key]) for a in part)
            for key,title in columns.items():
                vals = [float(a[key]) for a in part if a[key]]
                row[title] = round(np.mean(vals),6) if vals else ''
            result.append(row)
    with (ROOT/'等时逐段.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        w = csv.DictWriter(fp,fieldnames=list(result[0]))
        w.writeheader()
        w.writerows(result)

def regression():
    old = t.rows(OLD/'segments.csv')
    tested = []
    for a in t.rows('segments.csv'):
        if a['arm'] not in ['ref8','live'] or a['view']!='net': continue
        b = next(s for s in old if s['step']==a['step'] and s['arm']==a['arm'].replace('8',''))
        assert all(int(a[k])==int(b[j]) for k,j in [('frames','frames'),('ok','ok_n'),('center','center_n')])
        errors = [abs(float(a[k])-float(b[k])) for k in ['Y','sigma','E100','E100norm']]
        if int(a['ok']):
            errors += [abs(float(a[k])-float(b['ok_'+k])) for k in
                       ['skinY','white240','nose_white','nose_p99','R_B','E_out']]
        assert max(errors)<.00001
        tested.append(dict(arm=a['arm'],step=a['step'],ok=a['ok'],max_error=max(errors)))
    assert len(tested)==20
    t.write('agreement.csv',tested)

def intervals():
    timeline = t.rows('timeline.csv')
    out = []
    for (k,v),rows in groupby(timeline,lambda a:(a['arm'],a['view'])):
        seq = list(rows)
        assert all(int(row['index'])==i for i,row in enumerate(seq))
        for cond in ['ok','center','stable']:
            for val,g in groupby(seq,lambda a:a[cond]):
                part = list(g)
                i,j = int(part[0]['index']),int(part[-1]['index'])+1
                out.append(dict(arm=k,view=v,rule=cond,passed=val,start=i,stop=j,frames=j-i,
                                start_s=i/24,stop_s=j/24,start_step=part[0]['step'],end_step=part[-1]['step']))
    t.write('intervals.csv',out)

def endpoint(arm,n):
    i = 102*n-1
    if n==0:p,idx = t.live(2),118
    elif arm=='live':p,idx = t.live(3+i//119),i%119
    else:
        folder = OLD if arm=='ref8' else RUNS[arm][0]
        if not (folder/f'jobs/ref{n}.history.json').exists():return
        p = clip(folder,history(folder,n),'join')
        idx = t.length(p)-1
        assert idx==119+i
    return next(t.frames(p,idx))

def light():
    values = []
    groups = []
    for arm in ['live','ref8',*RUNS]:
        strips = []
        for n in range(6):
            frame = endpoint(arm,n)
            if frame is None: break
            y = cv.cvtColor(frame,cv.COLOR_BGR2GRAY)
            band = cv.GaussianBlur(y.astype('f'),(0,0),5)[:28].mean(0)
            x = int(band.argmax())
            values.append(dict(arm=arm,index=102*n-1,t=(102*n-1)/24,sample=n,peak_x=x,peak_Y=band[x]))
            strips.append(frame[:105])
        if len(strips)==6:
            groups.append(np.vstack(strips))
    if groups:
        cv.imwrite(str(ROOT/'qc'/'background.png'),np.hstack(groups))
    t.write('background.csv',values)

def complete():
    meta = t.rows('settings.csv')
    windows = t.rows('windows.csv')
    timing = []
    for arm in ['ref8',*RUNS]:
        jobs = [a for a in meta if a['arm']==arm]
        assert len(jobs)==10 and all(int(a['drop'])==22 and int(a['net'])==102 for a in jobs)
        assert len(set(a['prompt_sha'] for a in jobs))==1
        assert len(set(a['join'] for a in jobs))==10
        assert all(a['join']==b['source'] and a['latent']==b['parent_latent']
                   for a,b in zip(jobs,jobs[1:]))
        totals = [a for a in windows if a['arm']==arm and a['window']=='all']
        assert len(totals)==3 and all(int(a['frames'])==1020 for a in totals)
        valid = int(next(a['ok'] for a in totals if a['view']=='net'))
        seconds = sum(float(q['seconds']) for q in jobs)
        timing.append(dict(arm=arm,render_s=seconds,mean_s=seconds/10,rtf=seconds/42.5,valid=valid,
                           valid_s=valid/24,cost_per_valid_s=seconds/(valid/24)))
    assert len(set(a['job'] for a in meta))==len(set(a['join'] for a in meta))==30
    t.write('timing.csv',timing)

if __name__=='__main__':
    (ROOT/'qc').mkdir(exist_ok=True)
    regression()
    intervals()
    light()
    if (ROOT/'B/jobs/ref10.history.json').exists():
        complete()
        aligned()
