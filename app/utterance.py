"""One immutable transcript for dialogue, TTS provenance and H3 conditioning."""
import hashlib,json,re,wave
from pathlib import Path
def sentences(text):
 return re.findall(r'[^。！？!?；;\n]+[。！？!?；;\n]*',text)
def bounded_text(text,limit=100):
 if len(text)<=limit:return text,False
 result=''
 for sentence in sentences(text):
  if len(result)+len(sentence)>limit:break
  result+=sentence
 return result,True
def manifest(audio,text):
 data={'text':text,'text_sha256':hashlib.sha256(text.encode()).hexdigest(),'audio_sha256':hashlib.sha256(Path(audio).read_bytes()).hexdigest()}
 Path(audio).with_suffix('.transcript.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def validate(audio,text,prompt,frames=None):
 try:
  data=json.loads(Path(audio).with_suffix('.transcript.json').read_text(encoding='utf-8'))
  with wave.open(str(audio),'rb') as w:duration=w.getnframes()/w.getframerate()
  if duration>15 or len(text)>100 or frames is not None and ((frames-5)%17 or abs(duration-frames/24)>1/44100):
   raise ValueError('台词或音频时长/帧数超出约束')
  for key in ('text','text_sha256','audio_sha256'):data[key]
 except (OSError,KeyError,json.JSONDecodeError,wave.Error) as e:
  raise ValueError('缺失或无效的 TTS 台词/音频凭证') from e
 dialogues=re.findall(r'<d>\[Chinese\] (.*?)</d>',prompt,re.S)
 if dialogues!=[text] or prompt.count('<d>')!=1 or prompt.count('</d>')!=1 or data['text']!=text or data['text_sha256']!=hashlib.sha256(text.encode()).hexdigest() or data['audio_sha256']!=hashlib.sha256(Path(audio).read_bytes()).hexdigest():
  raise ValueError('台词一致性校验失败：回复文本、TTS 输入或 H3 <d> 不一致')
 return data['text_sha256']
