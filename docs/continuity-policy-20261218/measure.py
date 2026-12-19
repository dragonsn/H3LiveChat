"""Decode published MP4s without registration, motion compensation or prompt scoring."""
import cv2, numpy as np, json, sys
from pathlib import Path
src,d=map(Path,sys.argv[1:])
jobs=json.loads((src/'jobs.json').read_bytes())
data={}
def frames(key):
    v=cv2.VideoCapture(str(src/(key+'.mp4')))
    images=[]
    while True:
        ok,frame=v.read()
        if not ok:break
        images.append(frame)
    v.release()
    return images
def mae(a,b):
    return float(cv2.absdiff(a,b).mean()/255)
def compare(key,row):
    f=frames(key)
    assert len(f)==row['frames']
    s=row['source']
    past=frames(s) if s else f
    if row['parent_sha']:
        assert row['parent_sha']==json.loads((src/(s+'.tail.handoff')).read_bytes())['sha256']
    before=[mae(x,y) for x,y in zip(past[-25:-1],past[-24:])]
    diff=[mae(x,y) for x,y in zip(f,f[1:])]
    data[key]=dict(first=round(mae(past[-1],f[0]),6) if s else None,
                   source_p95=round(float(np.percentile(before,95)),6),first_24_peak=round(max(diff[:23]),6),
                   p95=round(float(np.percentile(diff,95)),6),last=round(mae(past[-1],f[-1]),6))
    boxes=[]
    for label,img in [('parent',past[-1]),('first',f[0]),('1s',f[24]),('middle',f[len(f)//2]),('last',f[-1])]:
        im=cv2.resize(img,(194,194),interpolation=cv2.INTER_AREA)
        im=cv2.copyMakeBorder(im,23,0,1,1,cv2.BORDER_CONSTANT,value=(30,30,30))
        cv2.putText(im,key+' / '+label,(5,16),cv2.FONT_HERSHEY_SIMPLEX,.45,(244,244,244),1,cv2.LINE_AA)
        boxes.append(im)
    return np.hstack(boxes)

for section,keys in [('pose',['riseOld','rise','sitOld','sit']),('scene',['talk','skill','place'])]+[(k,[k+x for x in ('Old','Layout','Bridge')]) for k in ('outfit','style','light','morph')]:
    tiles=[compare(k,jobs[k]) for k in keys if k in jobs]
    if tiles:cv2.imwrite(str(d/(section+'.jpg')),np.vstack(tiles),[cv2.IMWRITE_JPEG_QUALITY,93])
if 'frame2' in jobs:
    groups=[('riseOld'+i,'rise'+i,'frame'+(i or '0')) for i in ('','1','2')]
    for k in ('rise1','rise2'):
        a,b=k[:-1]+'Old'+k[-1],k
        assert jobs[a]['seed']==jobs[b]['seed']
    rows=[]
    for i,group in enumerate(groups):
        tiles=[]
        for k in group:
            tile=compare(k,jobs[k])
            tiles.append(tile[:,-196:])
        rows.append(np.hstack(tiles))
    cv2.imwrite(str(d/'framing.jpg'),np.vstack(rows))
if 'follow2' in jobs:
    rows=[]
    for i in range(3):
        tiles=[]
        for k in ['rise'+(str(i) if i else '')]+[key+str(i) for key in ('track','wide','follow')]:
            tiles.append(compare(k,jobs[k])[:,-196:])
        rows.append(np.hstack(tiles))
    cv2.imwrite(str(d/'rig.jpg'),np.vstack(rows))
if 'end2' in jobs:
    rows=[]
    for i in range(3):
        tiles=[]
        for prefix in ['seated','follow','down','up','end']:
            k='seated' if prefix=='seated' else prefix+str(i)
            tiles.append(compare(k,jobs[k])[:,-196:])
        rows.append(np.hstack(tiles))
        compare('downOld'+str(i),jobs['downOld'+str(i)])
    cv2.imwrite(str(d/'cycle.jpg'),np.vstack(rows))
    cv2.imwrite(str(d/'final.jpg'),np.vstack([compare(k,jobs[k]) for k in ('riseOld','follow0','downOld0','down0')]))
    for i in ('0','1','2'):
        for key,old in [('follow'+i,'riseOld'+(i if i!='0' else '')),('down'+i,'downOld'+i)]:
            def prompt(k):
                return json.loads((src/(k+'.raw.submitted.json')).read_bytes())['prompt']
            cue='The camera tracks the face in a smooth vertical tilt. Keep the eyes in the upper third of the frame. '
            assert jobs[key]['seed']==jobs[old]['seed'] and jobs[key]['source']==jobs[old]['source']
            assert prompt(key)==cue+prompt(old).replace('One person.','The same person.')
if 'morphLater' in jobs:
    rows=[]
    for k in ('outfit','style','light','morph'):
        row=[compare(k+'Bridge',jobs[k+'Bridge'])[:,-196:]]
        for suffix in ('Next','Later'):
            key=k+suffix
            t=compare(key,jobs[key])
            row.extend([t[:,196:392],t[:,-196:]])
        rows.append(np.hstack(row))
    cv2.imwrite(str(d/'follow.jpg'),np.vstack(rows))
for k in ('rise','sit'):
    if k in jobs:
        def prompt(name):
            return json.loads((src/(name+'.raw.submitted.json')).read_bytes())['prompt']
        assert jobs[k]['seed']==jobs[k+'Old']['seed']
        assert prompt(k+'Old').replace('One person.', 'The same person.')==prompt(k)
(d/'metrics.json').write_text(json.dumps(data,indent=2))
(d/'jobs.json').write_text(json.dumps(jobs,indent=2))
for k,v in data.items():print(k, v['first'],v['last'])
