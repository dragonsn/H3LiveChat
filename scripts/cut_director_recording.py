"""Cut synchronized audio/video excerpts; preserve the original recording."""
import json,sys,subprocess,hashlib
from pathlib import Path
p=Path(sys.argv[1]);r=json.loads((p/'result.json').read_text('utf-8'))
origin=next(m['at_ms'] for m in r['diagnostics']['marks'] if m['name']=='recording_start')
source=p/'canvas-audio-90s.webm';indexed=p/'canvas-audio-indexed.webm'
subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-map','0','-c','copy',str(indexed)],check=True)
manifest={'source':str(source.resolve()),'sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'recording_start_ms':origin,'clips':[]}
for row in r['rounds']:
 start=max(0,(row['first_frame']['at_ms']-origin)/1000-.5)
 end=(row['end']['at_ms']-origin)/1000+.4
 dest=p/f'action-{row["round"]}.mp4'
 subprocess.run(['ffmpeg','-v','error','-y','-i',str(indexed),'-ss',str(start),'-t',str(end-start),'-map','0:v:0','-map','0:a:0','-c:v','libx264','-preset','fast','-crf','18','-c:a','aac','-b:a','128k','-movflags','+faststart',str(dest)],check=True)
 manifest['clips'].append({'file':str(dest.resolve()),'start_s':start,'end_s':end,'audio':'same live recording, no substituted track','video':'same live recording, no missing beginning'})
(p/'clip-cuts.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf-8')
print(json.dumps(manifest,ensure_ascii=False,indent=2))
