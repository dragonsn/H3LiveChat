"""Separate check on the three encoded audio streams. Exports no media or PCM."""
from joint100 import OUT, source, joint, standard, ThreadPoolExecutor, audio, np, tempfile, Path, json, hashlib, av
def compare():
    urls=['standard','joint_cap','joint_fast']
    prior=json.loads((OUT/'joint100.json').read_text('utf8'))
    report={}
    with tempfile.TemporaryDirectory(dir=OUT) as tmp,ThreadPoolExecutor(max_workers=1) as pool:
        tmp=Path(tmp)
        for mode in urls:
            target=tmp/(mode+'.mp4')
            if mode=='standard':standard(source,target,tmp/'tail.png',pool)
            else:joint(source,target,tmp/'tail.png',pool,mode)
            with av.open(str(target)) as f:
                a=f.streams.audio[0]
                digest=hashlib.sha256(b''.join(bytes(p) for p in f.demux(audio=0))).hexdigest()
                assert digest==prior[mode]['aac_packet_sha256']
                seconds=float(a.time_base*a.duration)
            y,gate=audio(target,'external')
            y=y[:round(seconds*16000)].astype('float64')
            if mode=='standard':ref=y
            assert len(ref)==len(y)
            n=1<<(len(ref)*2-1).bit_length()
            cc=np.fft.irfft(np.fft.rfft(y,n)*np.conj(np.fft.rfft(ref,n)),n)
            lag=int(np.argmax(cc));lag=lag-n if lag>n//2 else lag
            report[mode]=dict(samples=len(y),onset_ms=gate[0]*10,quiet_ms=gate[1]*10,empty=gate[2],relative_lag_samples=lag,
               correlation=float(np.corrcoef(y,ref)[0,1]),rms_error=float(np.mean((y-ref)**2)**.5),same_aac_as_trials=True)
    (OUT/'joint_audio.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(report)
if __name__=='__main__':compare()
