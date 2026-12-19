"""Isolated adaptation of the supplied drift8 I2 clip and ref jobs."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OLD = ROOT.parent / "drift8"
sys.path.insert(0, str(OLD))
import run as r

LOCK = ("The camera is locked on her face for the entire shot. Her head stays perfectly still, "
        "her face centered and fully visible from forehead to chin in every frame. "
        "Her eyes stay at the same position and the same distance apart on screen. "
        "Keep the exact same framing and camera distance throughout. "
        "No head turn, no leaning, no camera movement, no zoom, no pan, no tilt, no cuts.")
PREFIX = ("Static locked-off tripod shot. Her entire face stays exactly in the center of the frame. "
          "She holds her head motionless facing the camera. Her nose stays on the vertical centerline. "
          "Fixed camera, identical framing and face size from start to finish.")
PARENT = "3d622bcb2f6da03442865f1d175d969e09c7d8c10094ff43bbc5a753f3cd07f1"

def setup(folder):
    r.W = folder
    r.base = folder / 'lab'
    r.jobs = folder / 'jobs'
    assert r.sha(OLD/'lab/input/I2.mp4') == r.sha(r.live(2)) == PARENT

def locked(g, lock):
    a = g['328']['inputs']
    assert a['prompt'] == r.prompt + ' <Video 1>'
    a['prompt'] = (lock + ' ' + a['prompt'] if lock == PREFIX
                   else r.prompt + ' ' + lock + ' <Video 1>')
    return g

def replay(folder, lock):
    setup(folder)
    build = r.graph
    def graph(arm, n):
        g = build(arm, n)
        assert g == r.read(OLD/f'jobs/ref{n}.api.json')
        return locked(g, lock)
    r.graph = graph
    with r.host():
        assert r.sha(r.base/'input/I2.mp4') == PARENT
        for n in range(1, 11):
            if (ROOT/'STOP').exists():
                return
            r.run('ref', n)

if __name__ == '__main__':
    if sys.argv[1:] == ['B']:
        replay(ROOT/'B', PREFIX)
    else:
        replay(ROOT, LOCK)
