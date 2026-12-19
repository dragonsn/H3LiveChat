"""Paired checks, separate prompt tags and guide spans. Same isolated ComfyUI."""
from sato import *
if __name__=='__main__' and sys.argv[1:]==['--run']:
    with start(compat=True):
        for label,opts in [('same7',{}),('short7',{'window':5}),('dual7',{'tag':True}),('ref2',{'tag':True})]:
            if (HERE/'sato'/f'{label}.history.json').exists() and read(HERE/'sato'/f'{label}.history.json')['status']['status_str']=='success':continue
            try:submit(label,graph(label,'I1.mp4' if label=='ref2' else 'I6.mp4',**opts))
            except (ValueError,RuntimeError) as ex:print(label,str(ex)[:500],flush=True)
            time.sleep(12)

