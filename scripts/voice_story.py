"""Drive the multilingual film and game story through the actual v2 microphone."""
import argparse
import asyncio
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import voice_regression as vr

STORY = vr.DOC/'story'


def story_checks(row, obs, events, before, after, snap, target, typed, errors):
    vr.validate(row,obs,events,before,after,snap,target,typed,errors)
    ck = row['checks']
    current = [e for e in events if e.get('revision')==row['revision']]
    clips = [e for e in current if e['event']=='segment']
    fields = after['fields']
    role = after['preset']
    row['identity'] = fields.get('identity','')
    row['scene'] = fields.get('scene','')
    row['active_world'] = fields.get('world','')
    row['camera'] = fields.get('camera_mode','')
    row['prompts'] = [c['director_prompt']['prompt'] for c in clips]
    starts = [m for m in obs['marks'] if m['name']=='clip_start' and m.get('kind')=='speech']
    ck['guest'] = bool(role.startswith('guest-') and re.search(r'\btifa\b',row['identity'],re.I))
    ck['same_cast'] = (role==snap['character'] and all(c['character']==role for c in clips)
        and bool(starts) and all(m['character']==role for m in starts)
        and any(e.get('target_role')==role for e in current if e['event']=='direction'))
    ck['role_transition'] = (role!=before['preset'])==bool(row.get('switch_role'))
    if row.get('side'):
        ck['side_view'] = bool(re.search('side|lateral|horizontal|profile|2[ -]?d',row['camera'],re.I))
    if row.get('world'):
        published = [m['at_ms'] for m in obs['marks'] if m['name']=='segment_received' and m.get('sequence')==clips[-1]['sequence']]
        row['overlap_ms'] = round(max(published,default=0)-row['first_at_ms'])
        released = any(m['name']=='cutscene_release' for m in obs['marks'])
        row['entry'] = 'cutscene' if released else 'single shot' if len(clips)==1 else 'multiple clips'
        if row.get('opening') or len(clips)>1:
            ck['streaming'] = len(clips)>1 and released and row['overlap_ms']>0
        row['detail'] = f"{row['entry']} · {len(clips)} clips · arrival of last clip relative to first frame {row['overlap_ms']} ms"
    if row.get('action'):
        ck['same_world'] = bool(row['active_world'] and row['active_world']==before['fields'].get('world'))
        ck['directed_action'] = any(re.search(row['action'],p.split('<d>')[0],re.I) for p in row['prompts'])
    spoken = {c['sequence'] for c in clips if c.get('text','').strip()}
    sounds = {m.get('sequence') for m in obs['marks'] if m['name']=='first_sound'}
    ck['spoken'] = bool(row['reply'] and spoken and spoken.issubset(sounds))
    row['spoken_sequences'] = sorted(spoken)
    if clips and clips[0]['sequence'] in spoken:
        ck['caption_visible'] = bool(row['layout']['caption'] and not row['layout']['hidden'])
    if row['language']=='ja':
        for key in ['english_direction','english_prompt','english_reply']:
            del ck[key]
        ck['japanese_direction'] = row['languages']==['ja']
        ck['japanese_prompt'] = all('[Japanese]' in c['director_prompt']['prompt'] for c in clips if c.get('text'))
        caption = row['layout']['caption']
        ck['japanese_caption'] = bool(re.search(row['meaning'],row['reply']) and re.search(r'[\u3040-\u30ff]',caption)
            and re.sub(r'\s+','',caption) in re.sub(r'\s+','',row['reply']))
        audio = row['output_asr']
        ck['japanese_audio'] = bool(audio and all(a['detected_language']=='ja' for a in audio)
            and any(re.search(row['meaning'],a['recognized'] or '') for a in audio))
        row['av_start_delta_ms'] = round(row['sound_at_ms']-row['first_at_ms']) if row['sound_at_ms'] else None
        ck['av_onset'] = row['av_start_delta_ms'] is not None and abs(row['av_start_delta_ms'])<600
        row['detail'] = f"Audio vs first frame {row['av_start_delta_ms']} ms · check lip motion in the recording"
    if row.get('restore_en'):
        ck['english_audio'] = any(a['detected_language']=='en' for a in row['output_asr'])


class Story(vr.Runner):
    validate = staticmethod(story_checks)


def audit(folder):
    """Re-evaluate captured marks without touching the original table or the service."""
    report=json.loads((folder/'report.json').read_text('utf8'))
    report['rechecked']=True
    actual={}
    sizes={g['name']:g['size'] for g in report['groups']}
    for r in report['cases']:
        if not r.get('audio') or r.get('error'):
            continue
        key=r['id']
        obs=json.loads((folder/'logs'/(key+'.json')).read_text('utf8'))
        r['live_pass']=r['pass']
        r['live_failed']=r['failed']
        r['checks']={k:v for k,v in r['checks'].items() if k in ('asr','echo','mic_on','mic_off')}
        story_checks(r,obs,obs['events'],obs['before'],obs['after'],
                     dict(character=r['actual'].split(' · ')[0]),sizes[r['group']],obs['typed'],obs['errors'])
        r['failed']=[k for k,v in r['checks'].items() if not v]
        r['pass']=not r['failed']
        actual[key]=dict(request=r['say'],transcript=r['heard'],prompts=r['prompts'],reply=r['reply'])
        print(key,r['failed'] or 'PASS')
    vr.save(folder/'director-prompts.json',actual)
    vr.write_report(folder,report,'recheck')
    return bool(report.get('restored') and not report.get('fatal') and all(r['pass'] for r in report['cases']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=STORY/'runs'/datetime.now().strftime('%Y%m%d-%H%M%S'))
    parser.add_argument('--base',default='http://127.0.0.1:8870')
    parser.add_argument('--timeout',type=float,default=210)
    parser.add_argument('--audit',type=Path,help='Recheck one captured story without opening the live app')
    parser.add_argument('--check-audio',action='store_true')
    parser.add_argument('--no-edit',action='store_true')
    args=parser.parse_args()
    if args.audit:
        raise SystemExit(0 if audit(args.audit) else 1)
    out=args.out.resolve()
    vr.require(not (out/'report.json').exists(),'Choose a fresh run directory')
    vr.TABLE=STORY/'commands.json'
    specs=json.loads(vr.TABLE.read_text('utf8'))
    print(out,flush=True)
    vr.synthesize(out/'audio',0)
    if out!=STORY:
        shutil.copyfile(vr.TABLE,out/'commands.json')
    if args.check_audio:
        raise SystemExit(0 if asyncio.run(vr.check_audio(out)) else 1)
    ok=Story(args,out).run(specs)
    audit(out)
    if not args.no_edit:
        subprocess.run([sys.executable,'-X','utf8',str(Path(__file__).with_name('voice_story_edit.py')),str(out)],check=True)
    raise SystemExit(0 if ok else 1)


if __name__=='__main__':
    main()
