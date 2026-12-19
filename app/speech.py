"""Windows installed voice. Single worker thread, independent of the GPU."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
import html
import json
import wave
import math
from pathlib import Path
from .media import command
from .utterance import manifest,sentences

pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='local-tts')

def sapi(text,voice,pitch,rate,path):
    if os.getenv('H3_ENABLE_LEGACY_TTS','0')!='1':raise RuntimeError('SAPI is disabled; use H3 audio=generate')
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    try:
        speaker=win32com.client.Dispatch('SAPI.SpVoice')
        matches=[v for v in speaker.GetVoices() if voice in v.GetDescription()]
        if not matches:raise RuntimeError('Windows voice not installed: '+voice)
        speaker.Voice=matches[0];speaker.Rate=rate
        stream=win32com.client.Dispatch('SAPI.SpFileStream');stream.Format.Type=22
        stream.Open(str(path),3,False);speaker.AudioOutputStream=stream
        try:speaker.Speak(f'<pitch absmiddle="{pitch}">{html.escape(text)}</pitch>',8)
        finally:stream.Close()
    finally:pythoncom.CoUninitialize()

async def synthesize(text,c,stem,duration):
    raw=stem.with_suffix('.raw.wav');audio=stem.with_suffix('.wav')
    await asyncio.get_running_loop().run_in_executor(pool,sapi,text,c['voice'],c['pitch'],c['rate'],raw)
    with wave.open(str(raw),'rb') as w:original=w.getnframes()/w.getframerate()
    # Reserve a silent mouth-closed lead/tail for seamless visual boundaries.
    lead=.36;tail=.38
    speed=max(1.,original/(duration-lead-tail));f=[]
    while speed>2:f.append('atempo=2');speed/=2
    f+=[f'atempo={speed:.6f}','aresample=44100','asetpts=N/SR/TB','adelay=360|360',
        f'apad=pad_dur={duration}',f'atrim=end_sample={round(duration*44100)}','asetpts=N/SR/TB']
    await command(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',raw,'-af',','.join(f),
                   '-ar','44100','-ac','2','-c:a','pcm_s16le',audio])
    manifest(audio,text)
    return audio,original

async def synthesize_bounded(text,c,stem,remaining_frames):
    """Drop complete trailing sentences; never cut a word or speed up to fit."""
    raw=stem.with_suffix('.raw.wav');audio=stem.with_suffix('.wav')
    original_text=text
    while text:
        await asyncio.get_running_loop().run_in_executor(pool,sapi,text,c['voice'],c['pitch'],c['rate'],raw)
        with wave.open(str(raw),'rb') as w:spoken=w.getnframes()/w.getframerate()
        needed=max(22,17*math.ceil(((spoken+.74)*24-5)/17)+5)
        cap=17*((remaining_frames-5)//17)+5
        if needed<=cap:break
        text=''.join(sentences(text)[:-1])
    if not text:return None
    frames=max(needed,min(124,cap));duration=frames/24
    await command(['ffmpeg','-hide_banner','-loglevel','error','-y','-i',raw,'-af',
        f'aresample=44100,adelay=360|360,apad,atrim=end_sample={round(duration*44100)},asetpts=N/SR/TB',
        '-ar','44100','-ac','2','-c:a','pcm_s16le',audio])
    manifest(audio,text)
    return {'audio':audio,'spoken':spoken,'text':text,'frames':frames,'duration':duration,'truncated':text!=original_text}
