"""Nonblocking host-stage timestamps; never invent CUDA kernel timestamps."""
import json,os,queue,threading,time,sys
from pathlib import Path

_queue=queue.Queue()
_thread=None
_lock=threading.Lock()
_errors=[]

def _write():
    while True:
        path,row=_queue.get()
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        except Exception as e:
            _errors.append({'path':str(path),'error':str(e),'at':time.time()})
            print('H3 日志写入失败: '+str(e),file=sys.stderr)
        finally:_queue.task_done()

def emit(stage,start,end,device='cpu',**meta):
    if device not in ('cpu','gpu','net'):raise ValueError('invalid pipeline device')
    path=Path(os.getenv('H3_PIPELINE_TIMELINE',str(Path(__file__).resolve().parents[1]/'runtime/pipeline_timeline.jsonl')))
    append(path,dict(stage=stage,start=start,end=end,duration_s=end-start,device=device,**meta))

def append(path,row):
    global _thread
    with _lock:
        if _thread is None:
            _thread=threading.Thread(target=_write,name='pipeline-log',daemon=True);_thread.start()
    _queue.put((Path(path),row))

def flush():
    _queue.join()
    if _errors:raise OSError('日志写入失败: '+json.dumps(_errors,ensure_ascii=False))
