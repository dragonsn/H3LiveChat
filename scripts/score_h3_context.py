"""Measure the seven published clips in a handoff run. No GPU or HTTP."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'releases/director-20261213-live'))
from app import media, native_asr


def metrics(a):
    b, g, r = a.mean((0, 1))
    y = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    dx = cv2.Sobel(y, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(y, cv2.CV_32F, 0, 1)
    m = cv2.magnitude(dx, dy)
    return dict(rg=r/g, e100=100*np.mean(m > 100), s_sigma=m.mean()/y.std())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=Path)
    parser.add_argument('--sface', type=Path)
    args = parser.parse_args()
    d = args.run
    detector = cv2.FaceDetectorYN.create(str(ROOT/'tools/vision/face_detection_yunet_2026may.onnx'),
                                        '', (320,512), 0.6)
    recognizer = cv2.FaceRecognizerSF.create(str(args.sface), '') if args.sface else None
    native_asr.ROOT = ROOT
    rows, tails, strips, stills = {}, {}, [], []
    for name in ['root', 'p1', 'p2', 'l1', 'l2', 'v1', 'v2']:
        meta = json.loads((d/f'{name}.json').read_text('utf8'))
        path = d/f'{name}.mp4'
        frames = media.frames_from(path)
        assert frames.shape == (100,512,320,3)
        tails[name] = frames[-1]
        parent = tails.get(meta['parent'])
        row = dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                   id=meta['job']['id'], seed=meta['request']['seed'],
                   render=meta['render'], ready=meta['ready'], onset=meta['onset'],
                   first_sound=meta['ready']+meta['onset'], **metrics(frames[-1]))
        if parent is not None:
            row.update(mae=255*media.mae(parent, frames[0]),
                       seam_rg=metrics(frames[0])['rg']-metrics(parent)['rg'])
        score = []
        for i in [0,10,20,30,40,50,60,70,80,90,99]:
            a = frames[i]
            faces = detector.detect(a)[1]
            if faces is None:
                continue
            face = max(faces, key=lambda f: f[2]*f[3])
            if recognizer:
                emb = recognizer.feature(recognizer.alignCrop(a,face)).copy().ravel()
                emb /= np.linalg.norm(emb)
            else:
                x,y,w,h = face[:4].astype(int)
                crop = a[max(y,0):y+h,max(x,0):x+w]
                emb = cv2.resize(cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY),(32,32)).astype(float)
                emb -= emb.mean()
                emb /= np.linalg.norm(emb)
            if name == 'root':
                reference = emb
            score.append(float((emb*reference).sum()))
        row['face_n'] = len(score)
        row['sface' if recognizer else 'crop_ncc'] = float(np.median(score)) if score else None
        row['asr'] = asyncio.run(native_asr.verify(path, []))['recognized']
        rows[name] = row
        print(name, {k:round(v,5) if isinstance(v,float) else v for k,v in row.items() if k!='sha256'})
        stills.append(np.hstack([cv2.resize(frames[i],(140,224)) for i in [0,4,10,25,50,75,99]]))
        if name!='root':
            strips.extend(np.hstack([cv2.resize(a[-120:],(160,60)) for a in frames[j:j+50:5]])
                          for j in (0,50))
    cv2.imwrite(str(d/'strips.jpg'),np.vstack(strips))
    cv2.imwrite(str(d/'samples.jpg'),np.vstack(stills))
    (d/'scores.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False),encoding='utf8')


if __name__ == '__main__':
    main()

