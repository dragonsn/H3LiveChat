"""Framing shared by the three edits and the browser's native PiP player."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parents[1]
INK='#071420'
SEA='#6df5cd'
SUN='#ffca76'
TEXT='#f7fbff'
SOFT='#bad0df'
SHARP='unsharp=5:5:0.34:3:3:0'
FPS=25


def read(path):
    return json.loads(path.read_text('utf8'))


def run(*args):
    subprocess.run(['ffmpeg','-y','-v','error','-nostdin',*map(str,args)],check=True)


def native(folder,row,seq):
    """Use the same video decoded in the browser, before UI composition and VP9 recording."""
    if not re.fullmatch('[0-9a-f]{12}',row['sid']) or seq not in row['sequences']:
        raise ValueError((row['id'],seq))
    dest=folder/'cache'/'sources'/f"{row['sid']}-{seq}.mp4"
    if not dest.is_file():
        release=read(folder/'report.json')['release']
        src=ROOT/'releases'/release/'runtime'/row['sid']/f'{seq:04}.mp4'
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(src,dest)
    return dest


def clean_players(folder,report):
    """One actual generated video per spoken reply, with audio and no player chrome."""
    dest=folder/'focus'
    dest.mkdir(exist_ok=True)
    for r in report['cases']:
        if r['id']=='stopvoice' and r.get('end_ms'):
            # A control has no generated reply. Keep the real mic strip and avatar.
            duration=(r['end_ms']-r['start_ms'])/1000
            start=r['start_ms']/1000+read(folder/'sync.json')[r['group']]['offset']
            vf=('[0:v]split=2[face][bar];[face]crop=552:752:114:468[main];'
                '[bar]crop=738:122:20:1548,scale=522:86:flags=lanczos[input];'
                '[main][input]overlay=15:650,format=yuv420p[out]')
            run('-ss',start,'-i',folder/'raw'/(r['group']+'.webm'),'-filter_complex',vf,
                '-map','[out]','-t',duration,'-c:v','libx264','-crf','15','-preset','veryfast',
                '-an','-movflags','+faststart',dest/'stopvoice.mp4')
            continue
        if not r.get('sequences') or 'first_at_ms' not in r:
            continue
        key=r['id']
        output=dest/(key+'.mp4')
        try:
            clips=[native(folder,r,s) for s in r['sequences']]
        except FileNotFoundError:
            # A remote or expired capture still has the unmodified screen recording.
            continue
        if output.exists() and output.stat().st_size and all(c.stat().st_mtime<=output.stat().st_mtime for c in clips):
            continue
        playlist=folder/'cache'/(key+'-player.txt')
        playlist.write_text(''.join("file 'sources/"+c.name+"'\n" for c in clips),'ascii')
        w,h=map(int,r['layout']['size'].split('x'))
        filters=[]
        if w==h:
            # The legacy standby portrait occupies the middle three quarters of a square.
            filters.append('crop=trunc(iw*.36)*2:ih')
        if w<h:
            filters.append('crop=iw:trunc(ih*.39)*2:0:trunc(ih*.06)')
        filters+=['setsar=1','format=yuv420p']
        limit=[]
        if 'stop_ms' in r:
            limit=['-t',max(.2,(r['stop_ms']-r['first_at_ms'])/1000)]
        run('-f','concat','-safe','0','-i',playlist,*limit,'-map','0:v','-map','0:a?',
            '-vf',','.join(filters),'-c:v','libx264','-threads','4','-preset','veryfast','-crf','14',
            '-c:a','aac','-b:a','160k','-movflags','+faststart',output)


def font(size,bold=True):
    return ImageFont.truetype('C:/Windows/Fonts/'+('segoeuib.ttf' if bold else 'segoeui.ttf'),size)


def label(draw,xy,text,px,fill=TEXT,anchor='lm',width=None,bold=True):
    f=font(px,bold)
    if width and f.getlength(text)>width:
        f=font(max(12,int(px*width/f.getlength(text))),bold)
    draw.text(xy,text,font=f,anchor=anchor,fill=fill)


def wrap(text,width,size):
    f=font(size)
    parts=[]
    for word in text.split():
        if not parts or f.getlength(parts[-1]+' '+word)>width:
            parts.append(word)
        else:
            parts[-1]+=' '+word
    return parts


def logo(draw,x,y,accent):
    for j,h in enumerate((10,18,30,17,24,11)):
        draw.rounded_rectangle((x+j*6,y-h//2,x+j*6+3,y+h//2),2,accent)


def panel(w,h):
    y,x=np.ogrid[:h,:w]
    a=np.exp(-((x-w*.18)**2+(y-h*.03)**2)/(w*h*.42))
    b=np.exp(-((x-w*.86)**2+(y-h*.88)**2)/(w*h*.34))
    return Image.fromarray(np.stack([6+5*a+12*b,14+26*a+12*b,23+26*a+32*b],axis=2).astype('uint8')).convert('RGBA')


def meter(draw,x,y,w,index,n,accent):
    for j in range(n):
        draw.rounded_rectangle((x+j*w/n,y,x+(j+1)*w/n-5,y+4),2,accent if j<index else '#3b5266')


def vertical(path,shot,i,n):
    bg=panel(720,1280)
    d=ImageDraw.Draw(bg)
    kind=shot.get('kind')
    cover=kind=='opening' if kind else shot['key']=='intro'
    accent=SUN if kind=='request' else SEA
    logo(d,33,33,accent)
    label(d,(80,32),'H3 Live Chat',23)
    if kind and not cover:
        phase={'settings':'SETTINGS','request':'VOICE COMMAND','alternate':'ALTERNATE TAKE',
               'response':'LIVE RESPONSE'}[kind]
        label(d,(262,33),phase,19,accent)
    label(d,(687,32),'VOICE DEMO' if cover else f'{i:02}   /   {n:02}',22,accent,'rm')
    label(d,(32,91),'Direct the scene by voice' if cover and not kind else shot['title'],45,width=657)
    d.rectangle((0,134,719,1113),(0,0,0,0))
    line='Start a conversation. Step into a game.' if cover and not kind else shot['line']
    if not line and kind=='response':
        line={'duel':'The lava arena','film':'Aboard the space station'}.get(shot['key'],'')
    size=33
    lines=wrap(line,658,size)
    while len(lines)>3 and size>20:
        size-=1
        lines=wrap(line,658,size)
    step,center=(38,1178) if kind else (41,1182)
    for j,t in enumerate(lines):
        label(d,(360,center+int(step*(j-(len(lines)-1)/2))),t,size,anchor='mm',width=658)
    if cover:
        label(d,(360,1245),'AI CHARACTERS    /    LIVE VIDEO',19,SEA,'mm')
    else:
        meter(d,32,1246,661,i,n,accent)
    bg.save(path)


def wide_card(path,shot,i,n,side=False):
    """Transparent overlays are composed at delivery resolution after video scaling."""
    kind=shot.get('kind','game')
    accent=SUN if kind=='request' else SEA
    phase={'request':'VOICE COMMAND','response':'LIVE RESPONSE','settings':'SETTINGS',
           'opening':'H3 LIVE CHAT','alternate':'ALTERNATE TAKE','game':'H3 LIVE CHAT'}[kind]
    title=shot['title']
    line=shot['line']
    if side:
        bg=panel(1280,720)
        d=ImageDraw.Draw(bg)
        edge=shot['edge']
        d.rectangle((0,0,edge-1,719),(0,0,0,0))
        x=edge+42
        space=1280-x-38
        logo(d,x,67,accent)
        label(d,(x+47,66),phase,20,accent)
        if i:
            label(d,(1242,66),f'{i:02} / {n:02}',19,SOFT,'rm')
        titles=wrap(title,space,49)
        for j,t in enumerate(titles):
            label(d,(x,179+j*56),t,49,width=space)
        y=210+56*(len(titles)-1)
        d.rounded_rectangle((x,y+21,x+76,y+25),2,accent)
        lines=wrap(line,space,31)
        for j,t in enumerate(lines):
            label(d,(x,y+86+j*40),t,31,width=space,bold=False)
        label(d,(x,610),'H3 Live Chat' if i else 'Games   /   Cinema   /   Japanese',24,bold=False,fill=SOFT)
        if i:
            meter(d,x,658,space,i,n,accent)
    else:
        # Full-width game action with a short gradient at each text baseline.
        y=np.arange(720)
        alpha=np.maximum(np.clip((126-y)/126,0,1)**1.4,np.clip((y-542)/177,0,1)**1.35)
        bg=Image.new('RGBA',(1280,720),INK)
        bg.putalpha(Image.fromarray(np.repeat((242*alpha).astype('uint8')[:,None],1280,axis=1)))
        d=ImageDraw.Draw(bg)
        logo(d,33,38,accent)
        label(d,(81,37),phase,21,accent)
        label(d,(640,37),title,36,anchor='mm',width=636)
        label(d,(1244,37),f'{i:02}   /   {n:02}',21,TEXT,'rm')
        lines=wrap(line,1180,31)
        for j,t in enumerate(lines):
            d.text((640,655+int(37*(j-(len(lines)-1)/2))),t,font=font(31),fill=TEXT,anchor='mm',
                   stroke_width=2,stroke_fill='#08101aca')
        meter(d,36,700,1213,i,n,accent)
    bg.save(path)


def scale(w,h):
    return f'scale={w}:{h}:flags=lanczos,setsar=1,{SHARP}'


def encode(source,seek,bg,chain,seconds,dest):
    # Every graph outputs a full-size base frame. Keep the independent UI text sharp.
    vf=chain+f';[base]fps={FPS},tpad=stop_mode=clone:stop_duration=1,format=yuv444p[b];'+\
       '[b][1:v]overlay=0:0:format=auto:shortest=1,setsar=1,format=yuv420p[out]'
    first=['-loop','1','-framerate',FPS] if source.suffix=='.jpg' else ['-ss',max(0,seek)]
    run(*first,'-i',source,'-loop','1','-framerate',FPS,'-i',bg,
        '-filter_complex',vf,'-map','[out]','-frames:v',round(seconds*FPS),'-c:v','libx264',
        '-threads',6,'-preset','veryfast','-crf','15','-an',dest)


def portrait_base(content):
    return content+',pad=720:1280:0:134[base]'


def game_panels(left):
    return ('[0:v]split=2[p][q];[p]crop=376:284:'+str(left)+':48,'+scale(720,544)+'[a];'
            '[q]'+scale(720,432)+'[c];[a]pad=720:1280:0:134:color=0x58e9c6[pad];'
            '[pad][c]overlay=0:682[base]')


def promo_shot(folder,shot,i,n,wide=False):
    key=shot['key']
    tag=('wide-' if wide else 'v-')+str(i)
    bg=folder/'cache'/(tag+'.png')
    dest=bg.with_suffix('.mp4')
    source=folder/'raw'/(shot['group']+'.webm')
    seek=shot['start']
    if wide:
        wide_card(bg,shot,i,n)
    else:
        vertical(bg,shot,i,n)
    if shot['group']=='landscape':
        rows={r['id']:r for r in read(folder/'report.json')['cases']}
        row=rows['city' if key=='streets' else key]
        source=native(folder,row,row['sequences'][1 if key=='streets' else 0])
        seek=.6 if key=='sit' else 0
        if wide:
            chain='[0:v]crop=640:360:0:12,'+scale(1280,720)+'[base]'
        else:
            # A close view of the player and a separate view of the entire playing field.
            left={'arena':0,'power':0,'sit':112,'stand':128,'prop':112}.get(key,126)
            chain=game_panels(left)
    elif key=='ask':
        source=folder/'screens'/'caption-off.jpg'
        seek=0
        chain=portrait_base('[0:v]crop=780:1062:0:378,'+scale(720,980))
    elif key in ('vertical','horizontal','history'):
        # Hold the real settings panel after the tap, before the drawer closes.
        first,span={'history':(.23,1.68),'vertical':(.28,1.13),'horizontal':(.32,1.10)}[key]
        seek+=first
        chain=portrait_base(f'[0:v]trim=duration={span},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=4,'
                            'crop=780:1062:0:378,'+scale(720,980))
    elif key in ('listen','stop','sing-in'):
        crop={'listen':'348:474:216:607','stop':'554:754:113:467','sing-in':'780:1062:0:196'}[key]
        strip='crop=460:122:160:1420,scale=392:104:flags=lanczos' if key=='stop' else 'crop=738:122:20:1548,scale=666:110:flags=lanczos'
        x=164 if key=='stop' else 27
        chain=(f'[0:v]split=2[face][bar];[face]crop={crop},'+scale(720,980)+'[large];'
               f'[bar]{strip},format=rgba,colorkey=0x000000:0.035:0.025[input];'
               f'[large][input]overlay={x}:854,pad=720:1280:0:134[base]')
    elif key in ('hello','long'):
        # Keep the continuous recording here so multiple source clips remain in sync.
        crop='554:754:113:467' if key=='hello' else '780:1062:0:202'
        chain=portrait_base(f'[0:v]crop={crop},'+scale(720,980))
    else:
        rows={r['id']:r for r in read(folder/'report.json')['cases']}
        row=rows['scene' if key=='intro' else key]
        source=native(folder,row,row['sequences'][0])
        seek=.35 if key=='intro' else 0
        chain=portrait_base('[0:v]crop=384:522:0:10,'+scale(720,980))
    print(tag,key,source.name,flush=True)
    encode(source,seek,bg,chain,shot['length'],dest)
    return dest


def story_shot(folder,shot,i,n,rows):
    kind,key=shot['kind'],shot['key']
    path=folder/'cache'/f'story-{i}.png'
    dest=path.with_suffix('.mp4')
    source=folder/'raw'/(shot['group']+'.webm')
    seek=shot['start']
    vertical(path,shot,shot['index'],n)
    if kind=='settings':
        seek+=.26
        chain=('[0:v]trim=duration=1.12,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=2,'
               'split=2[p][q];[p]crop=600:282:204:302,'+scale(720,338)+'[a];'
               '[q]crop=872:772:812:4,'+scale(720,638)+'[c];'
               '[a]pad=720:1280:0:134:color=0x58e9c6[pad];[pad][c]overlay=0:476[base]')
    elif kind=='request' and key in ('leap','coin','duel','kick','ice'):
        # Leave the UI labels outside the two synced crops. Keep the actual dictation strip.
        left=200 if key in ('kick','ice') else 490
        chain=(f'[0:v]split=3[p][q][bar];[p]crop=702:536:{left}:114,'+scale(720,550)+'[a];'
               '[q]crop=1288:542:200:110,'+scale(720,304)+'[c];'
               '[bar]crop=802:102:50:664,scale=666:84:flags=lanczos,format=rgba,'
               'colorkey=0x000000:0.035:0.025[input];'
               '[a]pad=720:1280:0:134:color=0x0c2130,drawbox=y=684:w=720:h=4:t=fill:color=0x58e9c6[pad];'
               '[pad][c]overlay=0:688[pair];[pair][input]overlay=27:1010[base]')
    elif kind=='request':
        if shot['group']=='landscape':
            x=576 if key=='sky' else 612
            crop=f'464:632:{x}:16'
            strip='802:102:50:664'
        else:
            crop={'recast':'348:474:216:607','film':'780:1062:0:196'}.get(key,'780:1062:0:312')
            strip='738:122:20:1548'
        chain=(f'[0:v]split=2[face][bar];[face]crop={crop},'+scale(720,980)+'[large];'
               f'[bar]crop={strip},scale=666:-2:flags=lanczos,format=rgba,colorkey=0x000000:0.035:0.025[input];'
               '[large][input]overlay=27:854,pad=720:1280:0:134[base]')
    else:
        if kind=='opening':
            if shot['group']=='reference':
                source=folder/'cache/reference.mp4'
            else:
                source=native(folder,rows['recast'],rows['recast']['sequences'][0])
                seek=0
        elif kind=='alternate':
            source=folder/'cache'/('studio-'+key+'.mp4')
            if not source.exists():
                shutil.copyfile(folder/'runs/pilot/cache'/(key+'-sample.mp4'),source)
            seek=0
        else:
            seq=int(Path(shot['sound']).stem.split('-')[-1])
            source=native(folder,rows[key],seq)
            seek=0
        if shot['group']!='landscape':
            y=12 if kind in ('opening','alternate') or key=='recast' else 58
            chain=portrait_base(f'[0:v]crop=384:522:0:{y},'+scale(720,980))
        elif key=='intro':
            chain=portrait_base('[0:v]crop=282:384:178:0,'+scale(720,980))
        else:
            left=0 if key in ('duel','kick','ice') else 132
            chain=game_panels(left)
    print(i,key,kind,source.name,flush=True)
    encode(source,seek,path,chain,shot['length'],dest)
    return dest
