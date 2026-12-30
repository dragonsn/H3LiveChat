"""Optional isolated CPU worker. Stdout contains coordinates only."""

import json
import sys
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

POINTS = [0, 2, 5, 7, 8, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]


def detector(model):
    vision = mp.tasks.vision
    base = mp.tasks.BaseOptions(
        model_asset_path=str(model), delegate=mp.tasks.BaseOptions.Delegate.CPU
    )
    return vision.PoseLandmarker.create_from_options(
        vision.PoseLandmarkerOptions(
            base_options=base,
            num_poses=4,
            min_pose_detection_confidence=0.36,
            min_pose_presence_confidence=0.4,
        )
    )


def measure(model, image):
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    height, width = rgb.shape[:2]
    bodies = []
    for start, end in [(0, 1), (0, 0.58), (0.42, 1)]:
        x = int(start * width)
        crop = rgb[:, x : int(end * width)].copy()
        scale = crop.shape[1] / width
        result = model.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
        for pose in result.pose_landmarks:
            points = {
                str(i): [
                    round(x / width + pose[i].x * scale, 5),
                    round(pose[i].y, 5),
                    round(-pose[i].z * scale, 5),
                    round(pose[i].visibility, 4),
                ]
                for i in POINTS
            }
            if min(points[k][3] for k in ["0", "11", "12"]) < 0.50:
                continue
            if not 0.005 < points["0"][0] < 0.995:
                continue
            if any(
                np.hypot(
                    other["0"][0] - points["0"][0],
                    (other["0"][1] - points["0"][1]) * height / width,
                )
                < 0.14
                for other in bodies
            ):
                continue
            bodies.append(points)
        if start == 0 and end == 1 and len(bodies) >= 2:
            break
    bodies.sort(key=lambda person: person["0"][0])
    # The prototype recognizes the studio's saturated teal case with a red cap.
    h, s, v = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    teal = ((h >= 73) & (h <= 99) & (s > 62) & (v > 83)).astype(np.uint8)
    red = (((h < 9) | (h >= 171)) & (s > 142) & (v > 118)).astype(np.uint8)
    k = max(3, width // 96) | 1
    mask = cv2.morphologyEx(teal, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    candidates = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
        0
    ]:
        x, y, w, b = cv2.boundingRect(contour)
        if not (
            0.05 * width < w < 0.5 * width and 0.5 < w / b < 3.5 and y > 0.28 * height
        ):
            continue
        patch = red[y : y + b, x : x + w]
        if patch.mean() < 0.009 or cv2.contourArea(contour) < w * b * 0.45:
            continue
        candidates.append(
            (
                int(patch.sum()),
                [(x + w / 2) / width, (y + b / 2) / height, w / width, b / height],
            )
        )
    return {"people": bodies, "prop": max(candidates)[1] if candidates else None}


if __name__ == "__main__":
    cv2.setNumThreads(1)
    image = cv2.imdecode(
        np.frombuffer(sys.stdin.buffer.read(), np.uint8), cv2.IMREAD_COLOR
    )
    with detector(Path(sys.argv[1])) as model:
        print(json.dumps(measure(model, image), allow_nan=False))
