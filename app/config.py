"""Load project-local settings without executing shell or printing secrets."""
import functools
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
VIDEO_DEFAULTS = dict(width=384, height=640, steps=4)


@functools.cache
def ref2va():
    """Resolve once, after the launcher has populated the process environment."""
    mode = (os.getenv('H3_REF_MODE') or 'fl2va').strip().lower()
    if mode not in ('fl2va', 'ref2va'):
        raise ValueError('H3_REF_MODE must be fl2va or ref2va')
    if mode == 'ref2va' and os.getenv('H3_DWD') == '1':
        raise ValueError('Ref2VA requires the ref2v four-step adapter, incompatible with H3_DWD')
    return mode == 'ref2va'


def video_overrides():
    """Launch overrides are transient. Never write them to engine.json."""
    values = {}
    for key in VIDEO_DEFAULTS:
        name = 'H3_' + key.upper()
        if os.getenv(name):
            try:
                values[key] = int(os.environ[name])
            except ValueError:
                raise ValueError(f'{name} must be an integer') from None
    if 'steps' in values and not 1 <= values['steps'] <= 16:
        raise ValueError('H3_STEPS must be between 1 and 16')
    return values

def load():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text('utf-8-sig').splitlines():
            line=line.strip()
            if not line or line.startswith('#') or '=' not in line:continue
            name,value=line.split('=',1);name=name.strip();value=value.strip()
            if not (name.startswith('H3_') or name in ('HTTPS_PROXY','HTTP_PROXY','NO_PROXY')):continue
            # Preserve separate quotes around individual character repositories.
            if (len(value)>=2 and value[0]==value[-1] and value[0] in ('"',"'")
                    and (name != 'H3_CHARACTER_PATHS' or value.count(value[0]) == 2)):
                value=value[1:-1]
            os.environ.setdefault(name,value)
    if not os.getenv('H3_LLM_KEY') and os.getenv('H3_LLM_KEY_FILE'):
        os.environ['H3_LLM_KEY']=Path(os.environ['H3_LLM_KEY_FILE']).read_text('utf-8-sig').strip()
