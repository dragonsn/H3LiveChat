from audit import *
out=[]
for s,n in [(F,4),(E,6)]:
 for j in range(1,n+1):
    p=target(s,j)
    with av.open(str(files(p)[1])) as a:
        st=a.streams.video[0];st.thread_count=1
        for i,u in enumerate(a.decode(st)):
            y=gray(u.to_ndarray(format='bgr24'))
            v=np.abs(cv.Sobel(y,cv.CV_16S,1,0))+np.abs(cv.Sobel(y,cv.CV_16S,0,1))
            out.append(dict(id=key(p),i=i,Y=y.mean(),C=y.std(),L1=v.mean(),L60=100*(v>60).mean(),S=grad(y).mean()))
save('cadence.csv',out)
x=np.array([[a[k] for k in ['C','L1','L60','S','Y']] for a in out]).reshape((10,124,-1))
print(x.mean(axis=1).round(2))
