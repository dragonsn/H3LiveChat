"""Build an isolated copy of the deployed protocol. Never import the root app."""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'releases/director-20261213-live'
PATCH = ROOT / 'patches/director-state.patch'


def copy_source(dest):
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    for name in ('app', 'static', 'characters', 'runtime'):
        (dest/name).mkdir()
    for src in [*(BASE/'app').glob('*.py'), BASE/'static/index.html', BASE/'characters/idle-beats.json']:
        (dest/src.relative_to(BASE)).write_text(src.read_text('utf8'), 'utf8', newline='\n')
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(dest.parent))
    # Also support rerunning after deployment. Only skip a fully applied patch.
    apply = ['git', '-c', 'core.autocrlf=false', 'apply', '--no-index']
    options = dict(cwd=dest, env=env, input=PATCH.read_text('utf8').encode('utf8'))
    if subprocess.run([*apply, '--reverse', '--check'], stderr=subprocess.PIPE, **options).returncode:
        subprocess.run(apply, check=True, **options)


def stage(dest):
    dest = dest.resolve()
    copy_source(dest)
    os.environ['H3_PIPELINE_TIMELINE'] = str(dest/'runtime/timeline.jsonl')
    sys.path.insert(0, str(dest))
    from app import director
    if director.ROOT != dest or director.STATE.exists():
        raise RuntimeError('Expected a fresh isolated director')
