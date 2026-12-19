"""Measure green remnants in every frame, using the existing face-tracked shirt ROI."""
import sys,json,csv
from pathlib import Path
import numpy as np
import cv2
from app.media import frames_from

for d in sorted(Path(sys.argv[1]).glob('01-red*')):
    rows=json.loads((d/'measurements.json').read_text('utf8'))['frames']
    table=[]
    for r,f in zip(rows,frames_from(d/'video.mp4'),strict=True):
        x,y,x2,y2=r['red']['roi']
        hsv=cv2.cvtColor(f,cv2.COLOR_BGR2HSV)
        green=cv2.inRange(hsv,(32,30,40),(90,255,255))
        table.append([r['frame'],x,y,x2,y2,r['red']['ratio'],cv2.countNonZero(green[y:y2,x:x2]),
                      cv2.countNonZero(green[175:,100:410])])
    with (d/'color.csv').open('w',newline='') as fp:
        w=csv.writer(fp);w.writerow(['frame','x0','y0','x1','y1','red_fraction','green_count','green_wide_count'])
        w.writerows(table)
    print(d.name,'initial',table[0][-2:],'last green frame',max((r[0] for r in table if r[-2]),default=None),
          'max green from 1s',np.max([r[-2:] for r in table[24:]],axis=0),'final',table[-1])
