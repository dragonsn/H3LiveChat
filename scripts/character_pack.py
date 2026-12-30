"""Validate one local character. Optionally normalize a source WAV before installation."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import character_pack as packs, config


def normalize(source):
    with wave.open(str(source), 'rb') as src:
        if src.getnchannels() != 1:
            raise ValueError('Provide a mono recording. Channels are never mixed down')
        if src.getnframes() < 5 * src.getframerate():
            raise ValueError('Provide at least five seconds of speech')
    with tempfile.TemporaryDirectory() as tmp:
        output = Path(tmp) / 'voice.wav'
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-t', '30', '-i', str(source),
                        '-af', 'loudnorm=I=-18:TP=-2:LRA=7', '-ar', str(packs.RATE),
                        '-c:a', 'pcm_s16le', str(output)], check=True)
        return output.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--normalize-from', type=Path, help='Install the first 30 seconds after validation')
    args = parser.parse_args()
    config.load()
    # Validate just this directory even when the server profile scans all packs.
    os.environ['H3_REF_MODE'] = 'fl2va'
    from app import director, storage
    folder = args.folder.resolve()
    voice = normalize(args.normalize_from.resolve()) if args.normalize_from else None
    actor = packs.load_pack(folder, director.FIELDS, voice=voice)
    if actor['id'] in director.CATALOG:
        raise ValueError('Character id already in the built-in catalog')
    if voice is not None:
        target = packs.local(folder, packs.read_profile(folder)['voice_ref'])
        if target == args.normalize_from.resolve():
            raise ValueError('Keep the source recording separate from voice_ref')
        target.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_bytes(target, voice)
    print(f"{actor['id']}: validated portrait, one speaker, {len(actor['knowledge'])} knowledge chunks")


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, EOFError, OSError, wave.Error, subprocess.CalledProcessError) as exc:
        sys.exit(f'Invalid character pack: {exc}')
