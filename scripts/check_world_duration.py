"""Decode an isolated entry render, verify its budget and sample the actual MP4."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def check(plan_path, folder):
    row, = json.loads(plan_path.read_bytes())
    clips = json.loads((folder/'render.json').read_bytes())
    target = row['entry_seconds']
    assert all(c['input'] == row['message'] for c in clips)
    assert len(clips) == (target+4)//5 <= 12
    frames = sum(c['frames'] for c in clips)
    assert target-.5 <= frames/24 <= target <= 60
    probes = []
    for name, count in [(c['file'], c['frames']) for c in clips] + [('cutscene.mp4', frames)]:
        path = folder/name
        probe = json.loads(subprocess.check_output([
            'ffprobe','-v','error','-count_frames','-show_entries',
            'stream=codec_type,codec_name,width,height,duration,nb_read_frames:format=duration',
            '-of','json',path]))
        video, = [s for s in probe['streams'] if s['codec_type']=='video']
        audio, = [s for s in probe['streams'] if s['codec_type']=='audio']
        assert int(video['nb_read_frames']) == count and int(audio['nb_read_frames']) > 0
        assert abs(float(video['duration']) - count/24) < .05
        assert abs(float(audio['duration']) - count/24) < .1
        assert float(probe['format']['duration']) <= 60
        assert f"{video['width']}x{video['height']}" == clips[0]['settings']['size']
        probes.append(dict(file=name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), **probe))
    subprocess.run(['ffmpeg','-v','error','-xerror','-y','-i',folder/'cutscene.mp4',
                    '-vf',f'fps=288/{frames},scale=192:-2,tile=6x2','-frames:v','1',
                    '-q:v','2',folder/'frames.jpg'],check=True)
    data = dict(message=row['message'], target_s=target, shots=len(clips), frames=frames, fps=24,
                duration_s=frames/24, video_s=float(video['duration']), mp4_s=float(probe['format']['duration']),
                render_s=round(sum(c['render_s'] for c in clips), 3), director_s=row['director_s'],
                settings=clips[0]['settings'])
    (folder/'measurement.json').write_text(json.dumps(dict(**data, probes=probes),ensure_ascii=False,indent=2),'utf8')
    print(folder.name, data)


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('plan', type=Path)
    args.add_argument('folder', type=Path)
    opt = args.parse_args()
    check(opt.plan, opt.folder)
