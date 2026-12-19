"""Browser-only injected missing-result test; not a latency benchmark."""
import asyncio,json,os,time
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
E=ROOT/'evidence/resilience/wait-contract';E.mkdir(parents=True,exist_ok=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')

async def main():
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--disable-sync'])
        context=await browser.new_context(viewport={'width':1200,'height':1000},record_video_dir=str(E/'browser'))
        async def local(r):
            u=urlparse(r.request.url)
            if u.hostname!='127.0.0.1' or u.port not in (8870,8871):await r.abort()
            else:await r.continue_()
        await context.route('**/*',local)
        page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        result={'injected':True,'method':'Only selected message POST responses are fulfilled without rendering; all timers run in real time. Recovery messages use real backend/H3.','timeline':[]}
        def log(event,**kw):result['timeline'].append({'event':event,'epoch':time.time(),**kw});print(event,kw,flush=True)
        try:
            await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4')
            await page.locator('#character').select_option('einstein');await page.wait_for_function('h3.session!==null')
            async def stall(r):
                sid=await page.evaluate('h3.session')
                current=await (await context.request.get('http://127.0.0.1:8870/api/sessions/'+sid)).json()
                await r.fulfill(json={'revision':current['revision']+1})
            async def send(text):
                await page.locator('#input').fill(text);await page.locator('#send').click()
            async def recovery(text):
                count=await page.evaluate('callDiagnostics.marks.filter(x=>x.name==="first_frame").length')
                await send(text)
                await page.wait_for_function('(n)=>callDiagnostics.marks.filter(x=>x.name==="first_frame").length>n',arg=count,timeout=45000)
            await page.route('**/messages',stall)
            await send('测试等待十二秒后继续说话。');log('injected_wait_started')
            await page.wait_for_function('callDiagnostics.marks.some(x=>x.name==="wait_released_12s")',timeout=16000)
            assert not await page.locator('#send').is_disabled()
            await page.screenshot(path=str(E/'released-12s.png'));log('released_after_12s')
            await page.unroute('**/messages',stall)
            await recovery('我们换个话题，聊聊明天的早餐。');log('new_utterance_played_before_old_30s_deadline')
            await asyncio.sleep(5.5)
            await page.route('**/messages',stall)
            await send('测试超过三十秒后显示重试入口。');log('second_injected_wait_started')
            await page.wait_for_function('callDiagnostics.marks.some(x=>x.name==="segment_timeout_30s")',timeout=34000)
            await page.locator('#retry').wait_for(state='visible');await page.screenshot(path=str(E/'failed-30s.png'))
            assert '测试超过三十秒' in await page.locator('#transcript').text_content()
            log('failure_visible_and_history_retained')
            await page.unroute('**/messages',stall)
            await recovery('上一段可以跳过，我们继续聊天。');log('new_utterance_after_timeout_played')
            result['state']=await page.evaluate('({marks:callDiagnostics.marks,max_static_s:h3.player.maxStatic,session:h3.session})')
            result['page_errors']=errors;result['passed']=True
        except Exception as e:
            result.update(passed=False,error=str(e));raise
        finally:
            (E/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            video=page.video;await context.close();await video.save_as(str(E/'wait-contract.webm'));await browser.close()

if __name__=='__main__':asyncio.run(main())
