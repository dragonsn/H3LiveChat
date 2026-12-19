from measure import *
from PIL import Image,ImageDraw,ImageFont
from scipy.ndimage import median_filter
def read_csv(name):
    with (W/name).open() as fp:return list(csv.DictReader(fp))
def board(title,names,labels,tiles,foot,path):
    w,h=tiles[0][0].shape[1::-1];pad=8
    width=134+(pad+w)*len(names);height=148+(h+pad)*len(labels)
    pic=Image.new('RGB',(width,height),'#F5F6F9')
    pen=ImageDraw.Draw(pic)
    def label(x,y,s,size=18,bold=False,color='#192D40'):
        font=ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)
        pen.text((x,y),s,font=font,fill=color,anchor='lm')
    label(16,30,title,25,True)
    for col,name in enumerate(names):label(122+col*(w+pad),75,name,18,True,'#284B62')
    for row,tag in enumerate(labels):
        y=96+row*(h+pad)
        label(16,y+h//2,tag,18,True)
        for col,tile in enumerate(tiles[row]):
            pic.paste(Image.fromarray(tile[:,:,::-1]),(122+col*(w+pad),y))
    label(16,height-27,foot,16,False,'#42576B')
    pic.save(W/path,quality=94,subsampling=0)
def plates():
    a=read_csv('alignment.csv')
    times=[30,36,38,40,45,50]
    heads=[];tiles=[[],[],[]]
    for t in times:
        q=next(v for v in a if float(v['t'])==t)
        n,j=int(q['idle']),int(q['frame'])
        heads.append(f'{t} s    I{n} / f{j}')
        b=frame(MOV,t*30)
        # stable viewport during this interval
        tiles[0].append(cv.resize(b[160:1024],(320,512),interpolation=cv.INTER_AREA)[86:390,26:266])
        for row,m in enumerate(['latent','off'],1):
            tiles[row].append(frame(sample(m,n),j)[86:390,26:266])
    board('同一段、同一帧位的面部对照',heads,['手机录屏','latent','off'],tiles,
          '上排取录屏视频区。中、下排取本地原始输出。列头为录屏秒数及最接近的线上待机段和帧号，帧号从 0 开始。','comparison.jpg')
    heads=['latent 原样','仅去 bloom','仅改 seed 44','只换光线句','只删场景句','中性场景与光','off 标准','off 同文']
    modes=['latent','nobloom','seed44','light','scene','neutral','pixel7','literal']
    tiles=[[cv.resize(frame(sample(m,7),j),(220,352),interpolation=cv.INTER_AREA) for m in modes] for j in (21,123)]
    board('从同一段 I6 的尾部出发，重放 I7',heads,['f21','f123'],tiles,
          '各列均为独立单段。前六列输入同一尾张量，后两列输入对应的发布尾 PNG。保留背景可看到改写场景和光线的代价。','controls.jpg')
    tiles=[[],[]]
    for n,j in [(6,123),(7,0),(7,60),(7,123),(8,60),(9,60)]:
        m,b,y,sh=features(frame(sample('latent',n),j))
        tiles[0].append(b)
        marks=b.copy()
        for z in regions.values():
            cv.drawContours(marks,cv.findContours(z.astype('uint8'),cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0],-1,(50,220,255),1)
        marks[sh&skin]=(235,195,0)
        tiles[1].append(marks)
    board('五点配准后的测量区域',['I6 / f123','I7 / f0','I7 / f60','I7 / f123','I8 / f60','I9 / f60'],
          ['配准图','测量区'],tiles,'黄色为额、鼻和双颊的固定取样范围。青色为局部偏亮且相对低饱和的像素，阴影边界也可能入选。','regions.jpg')
def plot():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties
    font=FontProperties(fname='C:/Windows/Fonts/msyh.ttc',size=12)
    bold=FontProperties(fname='C:/Windows/Fonts/msyhbd.ttc',size=15)
    rows=read_csv('frames.csv')
    fig,axes=plt.subplots(3,1,figsize=(12.2,6.7),dpi=132)
    fig.subplots_adjust(left=.065,right=.981,top=.847,bottom=.09,hspace=.43)
    fig.text(.025,.935,'连续六段重放',fontproperties=bold,color='#162f48')
    for idx,(ax,key,name) in enumerate(zip(axes,['skin_y','white','nose_p99'],['皮肤区域平均亮度 Y′','近白区域占比（%）','鼻部局部亮度差 P99（%）'])):
        ax.set_title(name,loc='left',fontproperties=font,color='#163047')
        for x in range(6):
            if x%2==0:ax.axvspan(x,x+1,color='#f2f5f8',zorder=0)
            if x==2:ax.axvspan(x,x+1,color='#ffefcf',zorder=1)
        for mode,color in [('latent','#046c86'),('off','#c35832')]:
            for n in range(5,11):
                q=[float(r[key]) for r in rows if r['mode']==mode and int(r['n'])==n]
                ax.plot(n-5+np.arange(124)/124,median_filter(q,7,mode='nearest'),color=color,lw=2,label=mode if n==5 else None)
        ax.set_xticks(np.arange(.5,6),[f'I{j}' for j in range(5,11)] if idx==2 else ['']*6)
        ax.set_xlim(0,6)
        ax.spines[:].set_visible(False)
        ax.tick_params(length=0,colors='#3d5266',pad=5)
        ax.grid(axis='y',color='#d9dfe4',lw=.6)
        if idx==0:ax.legend(loc='lower right',bbox_to_anchor=(1,1.03),ncol=2,frameon=False,fontsize=12)
    fig.text(.066,.015,'横轴按生成帧排列，每段 124 帧。曲线为段内 7 帧滑动中位数，未加入网页等候时间。',fontproperties=font,color='#485970')
    fig.savefig(W/'curves.png')
if __name__=='__main__':plates();plot()

