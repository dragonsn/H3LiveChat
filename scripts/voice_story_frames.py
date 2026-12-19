"""Create timestamped Japanese dialogue frames with the actual RMS audio envelope."""
import argparse
import json
import shutil
from pathlib import Path
import cv2
import numpy as np
from voice_promo import DOC, ROOT, RATE, read, pcm


def dialogue_frames(folder):
    data=read(folder/'report.json')
    result={}
    for row in data['cases']:
        if row.get('language')!='ja' or not row.get('sequences'):
            continue
        key=row['id']
        seq=row['sequences'][0]
        file=folder/'cache'/(key+'-sample.mp4')
        if not file.exists():
            src=ROOT/'releases'/data['release']/'runtime'/row['sid']/f'{seq:04}.mp4'
            shutil.copyfile(src,file)
        cap=cv2.VideoCapture(str(file))
        x=pcm(file)
        rms=np.sqrt(np.mean(x[:len(x)//480*480].reshape(-1,480)**2,axis=1))
        active=np.flatnonzero(rms>max(.008,rms.max()*.1))
        start=max(0,active[0]*.01-.18) if len(active) else 0
        end=min(len(x)/RATE-.08,active[-1]*.01+.23) if len(active) else 2
        samples=[]
        for t in np.linspace(start,end,12):
            cap.set(cv2.CAP_PROP_POS_MSEC,t*1000)
            ok,frame=cap.read()
            if not ok: raise ValueError((key,t))
            tile=np.full((373,192,3),(30,24,10),np.uint8)
            tile[29:349]=cv2.resize(frame,(192,320),interpolation=cv2.INTER_AREA)
            cv2.putText(tile,f'{t:.2f} s',(9,20),cv2.FONT_HERSHEY_SIMPLEX,.52,(215,242,228),1,cv2.LINE_AA)
            level=rms[max(0,int(t*100)-3):int(t*100)+4].mean()/max(.001,rms.max())
            cv2.rectangle(tile,(7,356),(7+int(176*level),366),(188,244,107),-1)
            samples.append(tile)
        cap.release()
        sheet=np.vstack([np.hstack(samples[:6]),np.hstack(samples[6:])])
        cv2.imwrite(str(folder/'screens'/(key+'-timing.jpg')),sheet)
        result[key]=dict(caption=row['layout']['caption'],audio=row['output_asr'],speech_onset_ms=row['av_start_delta_ms'],
                         source_sequence=seq,interval=[round(float(start),3),round(float(end),3)])
    (folder/'japanese.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),'utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',nargs='?',type=Path,default=DOC/'story')
    dialogue_frames(parser.parse_args().folder)
