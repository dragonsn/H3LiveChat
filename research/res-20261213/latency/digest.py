from tables import *
def savepart(k,txt):(D/(k+'.mdpart')).write_text(txt+'\n','utf8')
h={3:3.3,4:3.9}
summary=table('档位/题给基线/本次默认 n=6/vk10 首轮/vk10 复测/两轮合计 p50/较题给每段节省/达标条数')
for n in (3,4):
    a=fetch('vk10',n);b=fetch('vconfirm',n)
    c=a+b
    row(summary,n,f'{given[n]:.3f}',sec(group('base again end',n)),sec(a),sec(b) if len(b)==2 else '待验',f'**{sec(c)}**',f'{given[n]-p(c):.3f}',f"{sum(x['wall_s']<=h[n] for x in c)}/{len(c)}")
cost=[]
for n in (3,4):
    a=group('vk10 vconfirm',n);gap=given[n]-p(a)
    cost.append(f"{n} 步节省 {gap:.3f} 秒，还差 {1.1-gap:.3f} 秒")
print('\n'.join(summary))
print('；'.join(cost))
for n in (3,4):
    for cases in ('vk10 vconfirm','vkref vcheck','vstack0','skip'):
        a=group(cases,n)
        if a:print(n,cases,sec(a),m(a),[round(x['wall_s'],4) for x in a],issue(a,'OK'))

