"""Install the two small, checksum-pinned CPU vision assets for dialogue idle."""
import hashlib
from pathlib import Path
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import storage
from scripts import idle_mouth as mouth

URLS = {
    mouth.DETECTOR: 'https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/' + mouth.DETECTOR,
    mouth.MESH: 'https://github.com/yakhyo/mediapipe-face-mesh-onnx/releases/download/weights/' + mouth.MESH,
}


def main():
    mouth.VISION.mkdir(parents=True, exist_ok=True)
    for name, url in URLS.items():
        path = mouth.VISION / name
        digest = mouth.DIGESTS[name]
        if path.exists():
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                raise ValueError(f'Unexpected existing asset at {path}')
        else:
            with urllib.request.urlopen(url, timeout=30) as response:
                data = response.read(3_000_000)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f'Invalid download for {name}')
            storage.atomic_bytes(path, data)
        print('Verified', path)


if __name__ == '__main__':
    main()
