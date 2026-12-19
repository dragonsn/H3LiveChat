"""Read-only audit of original H3 / published speech pairs, CSV to stdout."""
import csv
import json
from pathlib import Path
import re
import subprocess
import sys

SESSION = Path(__file__).resolve().parents[1] / 'releases/latent-20261214-live/runtime/87579b24cca0'


def stage_lufs(path, filters, *, dualmono=False):
    meter = 'ebur128=framelog=verbose' + (':dualmono=true' if dualmono else '')
    result = subprocess.run([
        'ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-i', path,
        '-map', '0:a:0', '-af', ','.join([*filters, meter]),
        '-f', 'null', '-'
    ], capture_output=True, check=True, encoding='utf8', errors='replace').stderr
    return float(re.search(r'I:\s+([-\d.]+) LUFS', result).group(1))


def aac_packets(path, filters=None):
    args = ['ffmpeg', '-nostdin', '-v', 'error', '-i', path, '-map', '0:a:0']
    if filters is None:
        args.extend(['-c:a', 'copy'])
    else:
        if filters:
            args.extend(['-af', ','.join(filters)])
        args.extend(['-c:a', 'aac', '-b:a', '48k', '-ac', '1'])
    return subprocess.check_output([*args, '-f', 'adts', '-'])


def measure(path):
    stream, = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
        'stream=codec_name,channels,sample_rate,duration,bit_rate', '-of', 'json', path
    ]))['streams']
    result = subprocess.run([
        'ffmpeg', '-nostdin', '-hide_banner', '-nostats', '-i', path,
        '-map', '0:a:0', '-af', 'ebur128=framelog=verbose,volumedetect',
        '-f', 'null', '-'
    ], capture_output=True, check=True, encoding='utf8', errors='replace').stderr
    def value(pattern):
        return float(re.search(pattern, result).group(1))
    return dict(codec=stream['codec_name'], channels=stream['channels'], rate=stream['sample_rate'],
                bps=stream.get('bit_rate'), duration=stream['duration'],
                lufs=value(r'I:\s+([-\d.]+) LUFS'), mean_db=value(r'mean_volume: ([-\d.]+)'),
                peak_db=value(r'max_volume: ([-\d.]+)'))


def main():
    writer = None
    with (SESSION / 'events.jsonl').open(encoding='utf8') as events:
        for event in map(json.loads, events):
            if event['event'] != 'segment':
                continue
            seq = f"{event['sequence']:04}"
            raw, = SESSION.glob(seq + '.attempt*.h3.mp4')
            before, after = measure(raw), measure(SESSION / (seq + '.mp4'))
            skip, target = event.get('skip_frames', 0), event['frames']
            fresh = event.get('render_frames', target) - skip
            filters = []
            if skip:
                filters.extend([f'atrim=start={skip/24}', 'asetpts=PTS-STARTPTS'])
            if fresh != target:
                filters.append(f'atempo={fresh/target}')
            if filters:
                filters.extend(['apad', f'atrim=duration={target/24}'])
            row = dict(sequence=seq, role=event['role'], skip=skip, fresh=fresh, target=target,
                       timed_stereo_lufs=stage_lufs(raw, filters),
                       timed_mono_lufs=stage_lufs(raw, [*filters, 'aformat=sample_fmts=fltp:channel_layouts=mono']),
                       packets_match=aac_packets(raw, filters) == aac_packets(SESSION / (seq + '.mp4')))
            for stage, values in [('original', before), ('published', after)]:
                row.update({stage+'_'+key: val for key, val in values.items()})
            row['delta_lu'] = round(after['lufs'] - before['lufs'], 1)
            row['encode_delta_lu'] = round(after['lufs'] - row['timed_mono_lufs'], 1)
            row['published_dualmono_lufs'] = stage_lufs(SESSION / (seq + '.mp4'), [], dualmono=True)
            if writer is None:
                writer = csv.DictWriter(sys.stdout, row.keys(), lineterminator='\n')
                writer.writeheader()
            writer.writerow(row)


if __name__ == '__main__':
    main()
