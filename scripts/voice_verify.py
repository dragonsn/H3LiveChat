"""Audit a full English capture and both edits, optionally exporting a portable ZIP."""
import argparse
import hashlib
import json
import re
import subprocess
import wave
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT/'docs/voice-regression-20261218'


def check(condition, message):
    if not condition:
        raise ValueError(str(message))


def probe(path):
    data = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_entries',
        'stream=codec_name,codec_type,width,height,duration:format=duration,bit_rate',
        '-of', 'json', str(path)]))
    video = next(s for s in data['streams'] if s['codec_type']=='video')
    audio = next((s for s in data['streams'] if s['codec_type']=='audio'), None)
    if audio:
        check(abs(float(video['duration'])-float(audio['duration'])) < .08, path)
    return dict(pixels=[video['width'], video['height']], seconds=float(data['format']['duration']),
                bps=int(data['format']['bit_rate']), video=video['codec_name'],
                audio=audio['codec_name'] if audio else None)


def check_subtitles(path, duration):
    times = re.findall(r'(?m)^(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3})$',path.read_text('utf8'))
    def seconds(stamp):
        h,m,s,ms = map(int,re.split('[:,]',stamp))
        return h*3600+m*60+s+ms/1000
    last = 0
    check(times,path)
    for a,b in times:
        check(last <= seconds(a) < seconds(b) <= duration+.04,(path,a,b))
        last = seconds(b)
    return len(times)


def verify(folder):
    def read(name):
        return json.loads((folder/name).read_text('utf8'))
    results = read('report.json')
    check(results['restored'] and not results['active_sessions'], 'Incomplete cleanup')
    rows = {r['id']:r for r in results['cases']}
    specs = read('commands.json')
    check(all(r['pass'] for r in rows.values()), 'Resolve live failures before packaging')
    info = dict(recordings={}, inputs={}, edits={}, waiting_for_action={})
    for group in results['groups']:
        key = group['name']
        stream = probe(folder/'raw'/(key+'.webm'))
        expected = [1688,780] if key=='landscape' else [780,1688]
        check(stream['pixels']==expected and stream['seconds']>0,key)
        info['recordings'][key] = stream
    for spec in specs:
        key = spec['id']
        row = rows[key]
        check(row['say']==spec['say'] and row['checks']['voice_only'],key)
        if (folder/'review.html').exists():
            closeup=probe(folder/'focus'/(key+'.mp4'))
            check(closeup['video']=='h264' and closeup['seconds']>0,key)
        log = read('logs/'+key+'.json')
        check(not log['typed'],key)
        if 'transition' in row:
            from voice_regression import continuity
            start = next(m['at_ms'] for m in log['marks'] if m['name']=='input_submit')
            samples = [x for x in log['frames'] if start<=x[0]<row['first_at_ms']]
            stats = continuity(samples)
            check(stats['samples']>0 and stats['sampling_ms']<550 and stats['freeze_ms']<1200,key)
            info['waiting_for_action'][key] = stats
        check((folder/'screens'/(key+'.jpg')).stat().st_size>0,key)
        with wave.open(str(folder/row['audio'])) as src:
            check(src.getparams()[:3]==(1,2,16000),key)
            raw = src.readframes(src.getnframes())
            check(raw.startswith(bytes(48000)) and raw.endswith(bytes(54400)) and any(raw),key)
            info['inputs'][key] = src.getnframes()/16000
    cuts = read('edit.json')
    for shot in cuts:
        source = info['recordings'][shot['group']]
        check(0<=shot['start']<=source['seconds']-shot['length']+.04,shot['key'])
        for wav in shot.get('original',[]):
            check((folder/'cache'/wav).stat().st_size>44,wav)
    for name,size in [('promo',[720,1280]),('promo-landscape',[1280,720])]:
        clips = [c for c in cuts if name=='promo' or c['group']=='landscape']
        stream = probe(folder/(name+'.mp4'))
        check(stream['pixels']==size and stream['audio']=='aac' and stream['video']=='h264',name)
        check(abs(stream['seconds']-sum(c['length'] for c in clips))<.08,name)
        check(name!='promo' or 60<=stream['seconds']<=120,name)
        stream['subtitles'] = check_subtitles(folder/(name+'.srt'),stream['seconds'])
        stream['chapters'] = len(clips)
        info['edits'][name] = stream
    info['sha256'] = {}
    for pattern in ('audio/*.wav','raw/*.webm','promo*.mp4','promo*.srt','focus/*.mp4','frames/*.png','commands.json','report.json'):
        for file in sorted(folder.glob(pattern)):
            with file.open('rb') as src:
                digest = hashlib.sha256()
                for block in iter(lambda:src.read(1024*1024),b''):
                    digest.update(block)
                info['sha256'][file.relative_to(folder).as_posix()] = digest.hexdigest()
    (folder/'media.json').write_text(json.dumps(info,indent=2)+'\n','utf8')
    print('Verified',len(specs),'voice requests and',len(info['recordings']),'screen recordings')
    print(json.dumps(info['edits'],indent=2))


def bundle(folder):
    dest = folder/'voice-regression.zip'
    files = ['commands.json','report.md','report.json','media.json','review.html','edit.json','sync.json',
             'promo.mp4','promo-landscape.mp4','promo.srt','promo-landscape.srt']
    for pattern in ('raw/*.webm','audio/*.wav','logs/*.json','screens/*.jpg','cache/*-*.wav',
                    'cache/sources/*.mp4','focus/*.mp4','frames/*.png','frames/index.json',
                    'recheck.md','recheck.json','audio-check.json'):
        files.extend(p.relative_to(folder) for p in sorted(folder.glob(pattern)))
    base = DOC.relative_to(ROOT)
    with zipfile.ZipFile(dest,'w') as z:
        for name in files:
            z.write(folder/name,base/name)
        for script in ('voice_regression.py','voice_sapi.ps1','voice_review.py','voice_promo.py',
                       'voice_verify.py','voice_framing.py','test_voice_regression.py'):
            z.write(ROOT/'scripts'/script,Path('scripts')/script)
        for name in ('README.md','.gitignore'):
            z.write(DOC/name,base/name)
    with zipfile.ZipFile(dest) as z:
        check(z.testzip() is None,'Archive integrity error')
        print(dest,len(z.namelist()),'files')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?',default=DOC)
    parser.add_argument('--bundle',action='store_true')
    args = parser.parse_args()
    verify(args.folder)
    if args.bundle:
        bundle(args.folder)
