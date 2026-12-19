"""Monotonic stage timings with UTC epoch anchors; no prompt/reasoning capture."""
import time
from contextlib import contextmanager
from . import timeline

class Trace:
    def __init__(self,session=None,revision=None):
        self.origin=time.perf_counter();self.epoch=time.time();self.spans=[];self.marks=[]
        self.session=session;self.revision=revision
    @contextmanager
    def span(self,name,**meta):
        begin=time.perf_counter()
        try:yield
        finally:self.add(name,begin,time.perf_counter(),**meta)
    def add(self,name,begin,end,**meta):
        self.spans.append({'stage':name,'start_s':begin-self.origin,'end_s':end-self.origin,
            'duration_s':end-begin,'start_epoch':self.epoch+begin-self.origin,
            'end_epoch':self.epoch+end-self.origin,**meta})
        device=meta.pop('device','net' if name in ('llm_http_generation','director_parse','tela_http_total') else 'cpu')
        timeline.emit(name,self.epoch+begin-self.origin,self.epoch+end-self.origin,device,
            session=self.session,revision=self.revision,**meta)
    def mark(self,name,**meta):
        self.marks.append({'name':name,'offset_s':time.perf_counter()-self.origin,**meta})
    def export(self):
        return {'origin_epoch':self.epoch,'elapsed_s':time.perf_counter()-self.origin,
                'spans':list(self.spans),'marks':list(self.marks)}
