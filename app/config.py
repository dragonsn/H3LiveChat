"""Load project-local settings without executing shell or printing secrets."""
import os
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def load():
    p=ROOT/'.env'
    if p.exists():
        for line in p.read_text('utf-8-sig').splitlines():
            line=line.strip()
            if not line or line.startswith('#') or '=' not in line:continue
            name,value=line.split('=',1);name=name.strip();value=value.strip()
            if not (name.startswith('H3_') or name in ('HTTPS_PROXY','HTTP_PROXY','NO_PROXY')):continue
            if len(value)>=2 and value[0]==value[-1] and value[0] in ('"',"'"):value=value[1:-1]
            os.environ.setdefault(name,value)
    if not os.getenv('H3_LLM_KEY') and os.getenv('H3_LLM_KEY_FILE'):
        os.environ['H3_LLM_KEY']=Path(os.environ['H3_LLM_KEY_FILE']).read_text('utf-8-sig').strip()
