"""Offline replay of the archived fixed-camera pair. No requests to either service."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

import av
import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "releases/director-20261213-live"))
from app import adaptive, native_asr

DATA = ROOT / "evidence/latent-ab/controlled-fixed-camera"
ARCHIVE = json.loads((DATA / "ab.json").read_text("utf8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metrics(bgr):
    y = cv.cvtColor(bgr, cv.COLOR_BGR2GRAY)
    g = cv.magnitude(cv.Sobel(y, cv.CV_32F, 1, 0), cv.Sobel(y, cv.CV_32F, 0, 1))
    return [bgr[..., 2].mean() / bgr[..., 1].mean(), 100 * np.mean(g > 100), g.mean() / y.std()]


def face_features(image, detector, session):
    _, faces = detector.detect(image)
    if faces is None:
        return None
    face = max(faces, key=lambda f: f[2] * f[3])
    # SFace's canonical 112x112 five-point similarity transform.
    dst = np.array([[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
                    [41.5493, 92.3655], [70.7299, 92.2041]], np.float32)
    src = face[4:14].reshape(5, 2)
    a, b = src - src.mean(0), dst - dst.mean(0)
    u, singular, v = np.linalg.svd(a.T @ b)
    rotation = (u @ v) * (singular.sum() / (a*a).sum())
    transform = np.column_stack([rotation.T, dst.mean(0) - src.mean(0) @ rotation])
    aligned = cv.warpAffine(image, transform, (112,112))
    if session is None:
        x = cv.cvtColor(aligned, cv.COLOR_BGR2GRAY)[20:96, 20:92].astype(np.float32).ravel()
        x -= x.mean()
    else:
        blob = cv.dnn.blobFromImage(aligned, swapRB=True)
        x = session.run(None, {session.get_inputs()[0].name: blob})[0].ravel()
    return x / np.linalg.norm(x)


async def measure(mode, detector, session):
    path = DATA / (mode + ".mp4")
    with av.open(str(path)) as container:
        frames = list(container.decode(video=0))
    assert len(frames) == 328
    values, scores, faces = [], [], []
    for i, frame in enumerate(frames):
        bgr = frame.to_ndarray(format="bgr24")
        values.append(metrics(bgr))
        scores.append(int(adaptive.score(frame.to_ndarray(format="yuv420p")[:320])))
        if i % 12 == 0 or i == 327:
            faces.append(face_features(bgr, detector, session))
    assert faces[0] is not None
    cosine = [round(float(f @ faces[0]), 5) if f is not None else None for f in faces]
    data = ARCHIVE[mode]
    first = data["renders"][0]
    head = DATA / "pixel-1.mp4" if mode == "pixel" else path
    onset = (await native_asr.read_audio(head))["audio_onset_s"]
    result = dict(sha256=digest(path), frames=len(values), http_s=[r["http_wall_s"] for r in data["renders"]],
                  cache_hits=[r["job"]["tela"]["cache_hit"] for r in data["renders"]],
                  total_s=data["total_s"], asr_exact=data["asr"]["exact"], first_onset_s=onset,
                  first_available_s=first["http_wall_s"]+onset, subtitle_hits=sum(s>=500 for s in scores),
                  subtitle_peak=max(scores), face_cosine=cosine, face_min=min(x for x in cosine if x is not None),
                  face_median=float(np.nanmedian(np.array(cosine[1:],float))))
    for name, part in [("all",values), ("start",values[:24]), ("end",values[-24:])]:
        result[name] = dict(zip(["rg","e100_pct","s_over_sigma"], np.mean(part, axis=0).round(6).tolist()))
    return result


async def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--sface", type=Path)
    args=parser.parse_args()
    session=None
    if args.sface:
        import onnxruntime as ort
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=2
        opts.log_severity_level=3
        session=ort.InferenceSession(str(args.sface),opts,providers=["CPUExecutionProvider"])
    model=ROOT / "tools/vision/face_detection_yunet_2026may.onnx"
    detector=cv.FaceDetectorYN.create(str(model),"",(512,320),0.8)
    result=dict(source=str(DATA.relative_to(ROOT).as_posix()), yunet=digest(model),
                face_metric="SFace cosine" if session else "aligned grayscale NCC",
                sface=digest(args.sface) if session else None)
    for mode in ("pixel","latent"):
        result[mode]=await measure(mode, detector, session)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=="__main__":
    asyncio.run(main())
