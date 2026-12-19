"""Recompute the portrait fork from finished media. No service, state or GPU."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LABELS = 'root p1 p2 l1 l2 v1 v2'.split()
cv.setNumThreads(2)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def rgb_metrics(frame):
    gray = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
    g = cv.magnitude(cv.Sobel(gray, cv.CV_32F, 1, 0), cv.Sobel(gray, cv.CV_32F, 0, 1))
    return frame[:, :, 2].mean()/frame[:, :, 1].mean(), 100*(g > 100).mean(), g.mean()/gray.std()


def feature(image, detector, session):
    faces = detector.detect(image)[1]
    if faces is None:
        return None
    src = max(faces, key=lambda f:f[2]*f[3])[4:14].reshape(5,2)
    dst = np.float32([[38.2946,51.6963],[73.5318,51.5014],[56.0252,71.7366],
                      [41.5493,92.3655],[70.7299,92.2041]])
    matrix, _ = cv.estimateAffinePartial2D(src, dst, method=cv.LMEDS)
    aligned = cv.warpAffine(image, matrix, (112,112))
    if session is not None:
        x = session.run(None, {session.get_inputs()[0].name:cv.dnn.blobFromImage(aligned,swapRB=True)})[0].ravel()
    else:
        x = cv.cvtColor(aligned, cv.COLOR_BGR2GRAY)[20:96,20:92].astype(float).ravel()
        x -= x.mean()
    return x/np.linalg.norm(x)


def onset(path):
    raw = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1',
                                   '-ar','16000','-f','f32le','pipe:1'])
    x = np.frombuffer(raw,np.float32)
    rms = np.sqrt((x[:len(x)//160*160].reshape(-1,160)**2).mean(axis=1))
    return float(np.flatnonzero(rms > max(.008,rms.max()*.05))[0])*.01


def examine(folder, model=None):
    yunet = ROOT/'tools/vision/face_detection_yunet_2026may.onnx'
    detector = cv.FaceDetectorYN.create(str(yunet),'',(320,512),.65)
    session = None
    if model:
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = 2
        session = ort.InferenceSession(str(model),options,providers=['CPUExecutionProvider'])
    results = {'yunet':digest(yunet),'face':digest(model) if model else 'aligned grayscale NCC'}
    tails = {}
    for name in LABELS:
        info = json.loads((folder/(name+'.json')).read_text('utf8'))
        req,job = info['request'],info['job']
        assert (req['size'],req['steps'],req['frames'],job['frames']) == ('320x512',3,100,107)
        if '_digest' in req:
            assert digest(folder/Path(req['_context']).name) == req['_digest']
        path = folder/(name+'.mp4')
        cap = cv.VideoCapture(str(path))
        frames = [cap.read()[1] for _ in range(100)]
        assert not cap.read()[0] and frames[-1].shape == (512,320,3)
        cap.release()
        tails[name] = frames[-1]
        metrics = np.array([rgb_metrics(f) for f in frames])
        if name == 'root':
            ref = feature(frames[-1],detector,session)
            assert ref is not None
        sims = [float(f@ref) for i in [*range(0,100,5),99]
                if (f:=feature(frames[i],detector,session)) is not None]
        spans = []
        for i,frame in enumerate(frames):
            y = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)[434:474,10:310]
            if (cv.morphologyEx(y,cv.MORPH_GRADIENT,np.ones((3,3),np.uint8))>145).sum()>800:
                if not spans or spans[-1][1]+1 != i:
                    spans.append([i,i])
                else:
                    spans[-1][1]=i
        audio = onset(path)
        assert abs(audio-info['onset']) < .0001
        results[name] = dict(job=job['id'],sha256=digest(path),seed=req['seed'],parent=info['parent'],
            cache_hit=job['tela']['cache_hit'],render_s=round(info['render'],4),ready_s=round(info['ready'],4),
            onset_s=audio,first_s=round(info['ready']+audio,4),subtitle_candidates=spans,
            face_n=len(sims),face_median=round(float(np.median(sims)),4) if sims else None,
            seam_mae=round(float(cv.absdiff(tails[info['parent']],frames[0]).mean()),3) if name!='root' else None,
            mean=metrics.mean(axis=0).round(6).tolist(),last24=metrics[-24:].mean(axis=0).round(6).tolist())
    return results


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--sface',type=Path)
    args=parser.parse_args()
    print(json.dumps(examine(args.folder,args.sface),indent=2,allow_nan=False))
