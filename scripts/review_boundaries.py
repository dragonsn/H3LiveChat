"""Contact sheets from actual recording timestamps, including strongest seams."""
import json,cv2
from pathlib import Path
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence'
b=json.loads((E/'boundary-top.json').read_text());requests=[]
for i,x in enumerate(b['top']):
 t=(x['at_ms']-b['record_start_perf_ms'])/1000
 for j,delta in enumerate([-.08,.08,.3,.6]):requests.append((max(0,t+delta),i,j))
requests.sort();found={};cap=cv2.VideoCapture(str(E/'conversation-90s.webm'));n=0
while n<len(requests):
 ok,f=cap.read()
 if not ok:break
 t=cap.get(cv2.CAP_PROP_POS_MSEC)/1000
 while n<len(requests) and t>=requests[n][0]:
  _,i,j=requests[n];found[i,j]=Image.fromarray(cv2.cvtColor(f[:512],cv2.COLOR_BGR2RGB)).resize((384,256));n+=1
cap.release()
for part in range(2):
 sheet=Image.new('RGB',(1536,1120),'#222');d=ImageDraw.Draw(sheet)
 for row in range(4):
  i=part*4+row;x=b['top'][i];t=(x['at_ms']-b['record_start_perf_ms'])/1000
  for j,delta in enumerate([-.08,.08,.3,.6]):
   if (i,j) in found:sheet.paste(found[i,j],(j*384,row*280+24))
   d.text((j*384+6,row*280+5),f'{t+delta:.3f}s {x["from"]}->{x["to"]} diff={x["peak_mae"]:.4f}',fill='white')
 sheet.save(E/f'boundary-inspection-{part+1}.jpg')
