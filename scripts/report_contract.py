import csv,json,statistics as st,shutil
from pathlib import Path
from PIL import Image,ImageDraw
import cv2
E=Path('evidence/reply-contract');rows=[]
for tag in ['final-performance','final-after-poll','new-dialogue']:
 for row in json.loads((E/(tag+'.json')).read_text(encoding='utf-8')):
  s=row['segment'];t=s['tela'];q=s['quality'];health=s['health_before'];engine=t['wall_ms']/1000
  d={'test':tag,'trial':row['trial'],'session':row['session'],'frames':s['frames'],'duration_s':s['duration'],'tts_s':s['tts_s'],'encode_total_s':t['encode_ms']/1000,'dit_s':t['dit_ms']/1000,'vae_decode_s':t['decode_ms']/1000,'engine_io_s':t['io_ms']/1000,'engine_other_s':engine-sum(t[k]/1000 for k in ['encode_ms','dit_ms','decode_ms','io_ms']),'engine_wall_s':engine,'http_client_overhead_s':s['render_s']-engine,'qc_compute_s':q['qc_compute_s'],'video_audio_encode_s':q['video_transcode_s'],'other_s':s['total_s']-s['tts_s']-s['render_s']-q['qc_compute_s']-q['video_transcode_s'],'total_s':s['total_s'],'request_to_ready_s':row['request_to_ready_s'],'rtf':s['total_s']/s['duration'],'attempts':s['attempts'],'vram_free_mb':s['vram_free_mb'],'degraded_reason':s['degraded_reason'],'aux_resident':health['residency']['aux_resident']};rows.append(d)
with (E/'timings.csv').open('w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
last=[r for r in rows if r['test']=='new-dialogue'];med={k:st.median(r[k] for r in last) for k in last[0] if isinstance(last[0][k],(float,int)) and not isinstance(last[0][k],bool)};(E/'median.json').write_text(json.dumps(med,indent=2));print(med)
sheet=Image.new('RGB',(1536,340));draw=ImageDraw.Draw(sheet)
for j,r in enumerate(last):
 c=cv2.VideoCapture(f"runtime/{r['session']}/0001.mp4");c.set(cv2.CAP_PROP_POS_MSEC,2500);ok,frame=c.read();assert ok;sheet.paste(Image.fromarray(cv2.cvtColor(frame,cv2.COLOR_BGR2RGB)),(j*512,20));draw.text((j*512+5,3),f"Trial {j+1} 512x320 at 2.5s",fill='white');c.release()
sheet.save(E/'final-face-check.jpg');shutil.copy2('runtime/tela.stderr.log',E/'tela-final.log')
