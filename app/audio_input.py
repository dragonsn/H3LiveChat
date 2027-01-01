"""Meeting receive path only. Local neural VAD and bounded utterance gain.

No network, device setters, playback, or transcript corrections. Silero's
512-sample/64-context ONNX protocol follows the pinned upstream reference
recorded in Saved/FeishuCall/stt_repair/vad_provenance.json.
"""
from pathlib import Path
import hashlib
import numpy as np
from scipy.signal import resample_poly

MODEL = Path(__file__).resolve().parent/'data/silero_vad.onnx'
MODEL_SHA256 = 'f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31'

def dbfs(x):
    return float(20*np.log10(max(float(np.sqrt(np.mean(np.asarray(x,dtype=np.float64)**2))),1e-15)))

def mono(x):
    x=np.asarray(x,dtype=np.float32)
    if x.ndim==2:
        # Avoid stereo cancellation; choose the stronger receive channel.
        x=x[:,int(np.argmax(np.mean(x.astype(np.float64)**2,axis=0)))]
    if x.ndim!=1 or not len(x) or not np.isfinite(x).all():raise ValueError('Invalid receive PCM')
    return x.copy()

def normalize(x,target=-23.,max_gain_db=40.):
    x=mono(x); x-=np.mean(x,dtype=np.float64)
    raw=dbfs(x);peak=float(np.max(np.abs(x)))
    gain_db=min(max_gain_db,max(0.,target-raw),20*np.log10(.89/max(peak,1e-15)))
    y=(x*10**(gain_db/20)).astype(np.float32)
    return y,dict(input_rms_dbfs=raw,output_rms_dbfs=dbfs(y),gain_db=float(gain_db),peak_dbfs=float(20*np.log10(max(float(np.max(np.abs(y))),1e-15))))

class SpeechDetector:
    def __init__(self):
        import onnxruntime as ort
        if hashlib.sha256(MODEL.read_bytes()).hexdigest()!=MODEL_SHA256:
            raise RuntimeError('Local VAD model digest mismatch; do not start capture')
        opts=ort.SessionOptions();opts.intra_op_num_threads=1;opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(MODEL),sess_options=opts,providers=['CPUExecutionProvider'])
        self.reset()
    def reset(self):
        self.state=np.zeros((2,1,128),np.float32);self.context=np.zeros((1,64),np.float32)
        self.pending=np.empty(0,np.float32)
    def feed(self,x):
        self.pending=np.concatenate((self.pending,np.asarray(x,np.float32)));values=[]
        while len(self.pending)>=512:
            frame=self.pending[:512];self.pending=self.pending[512:]
            frame=frame.reshape(1,-1)
            data=np.concatenate((self.context,frame),axis=1)
            p,self.state=self.session.run(None,dict(input=data,state=self.state,sr=np.array(16000,np.int64)))
            self.context=frame[:,-64:].copy();values.append(float(p[0,0]))
        return values

class InputProcessor:
    def __init__(self):self.detector=SpeechDetector()
    def prepare(self,x,rate):
        x=mono(x)
        if rate!=16000:
            from math import gcd
            g=gcd(int(rate),16000);x=resample_poly(x,16000//g,int(rate)//g).astype(np.float32)
        y,meta=normalize(x)
        self.detector.reset();probs=self.detector.feed(np.pad(y,(0,512)))
        count=sum(p>=.5 for p in probs);peak=max(probs,default=0.)
        accepted=count>=3 and meta['input_rms_dbfs']>=-72
        meta.update(speech_frames=count,speech_ms=count*32,max_speech_probability=peak,accepted=accepted,
                    detector='Silero ONNX CPU; local only',sample_rate=16000)
        return y,meta

class MeetingVAD:
    """100 ms raw 48 kHz blocks. Pre-roll includes both onset blocks."""
    def __init__(self,silence_blocks=8,pre_roll_blocks=8):
        if pre_roll_blocks not in (4,8):raise ValueError('Expected 4 or 8 pre-roll blocks')
        self.pre_roll_blocks=pre_roll_blocks
        self.detector=SpeechDetector();self.silence_blocks=silence_blocks;self.reset()
    def reset(self):
        self.pre=[];self.parts=[];self.voiced=0;self.silence=0;self.active=False;self.samples=0
        self.detector.reset();self.last_probability=0.
    def feed(self,x):
        x=mono(x);n,_=normalize(resample_poly(x,1,3).astype(np.float32))
        probabilities=self.detector.feed(n)
        p=max(probabilities,default=0.);self.last_probability=p
        if dbfs(x)<-72:p=0.
        if not self.active:
            self.pre.append(x)
            if len(self.pre)>self.pre_roll_blocks:self.pre.pop(0)
            self.voiced=self.voiced+1 if p>=.6 else 0
            if self.voiced>=2:
                self.active=True;self.parts=self.pre[:];self.pre=[];self.silence=0
                self.samples=sum(map(len,self.parts))
        else:
            self.parts.append(x);self.samples+=len(x)
            self.silence=self.silence+1 if p<.35 else 0
            if self.silence>=self.silence_blocks or self.samples>=20*48000:
                result=np.concatenate(self.parts);self.reset();return result
        return None
