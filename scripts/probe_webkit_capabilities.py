import asyncio,json,os
from pathlib import Path
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def main():
 async with async_playwright() as p:
  b=await p.webkit.launch(headless=True);c=await b.new_context()
  async def route(r):
   if not r.request.url.startswith('http://127.0.0.1:8870/'):return await r.abort()
   await r.continue_()
  await c.route('**/*',route);page=await c.new_page();await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded')
  data=await page.evaluate('''()=>{const v=document.createElement('video');return {ua:navigator.userAgent,audioContext:typeof AudioContext,webkitAudioContext:typeof webkitAudioContext,mp4_h264_aac:v.canPlayType('video/mp4; codecs="avc1.4D401E, mp4a.40.2"'),mp4:v.canPlayType('video/mp4'),webm:v.canPlayType('video/webm')}}''')
  (ROOT/'evidence/ios-playback/webkit-capabilities.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8');print(data);await b.close()
asyncio.run(main())
