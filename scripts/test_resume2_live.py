"""Opt-in Chrome smoke against idle 8870, using only this test's own SID."""
import asyncio, sys, time
from pathlib import Path
import httpx
from playwright.async_api import async_playwright

base='http://127.0.0.1:8870'
root=Path(__file__).resolve().parents[1]

async def main():
    start=time.monotonic()
    def log(*args):print(round(time.monotonic()-start,1),*args,flush=True)
    async with httpx.AsyncClient(base_url=base,trust_env=False,timeout=12) as api, async_playwright() as pw:
        b=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={root / "runtime/voice-test.wav"}%noloop'])
        ctx=await b.new_context(permissions=['microphone'])
        sid=None
        try:
            for label in ['fresh','reopen']:
                health=(await api.get('/api/health')).json()
                assert health['active_sessions']==0 and health['tela'].get('sleeping'), 'busy'
                page=await ctx.new_page()
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('response',lambda r:log(r.request.method,r.status,r.url.split('/api/')[-1]) if '/api/sessions' in r.url and ('/events' in r.url or '/resume' in r.url or r.status>=400 or r.url.endswith('/sessions')) else None)
                await page.goto(base)
                await page.wait_for_function("window.h3?.session && h3.connection.status==='online' && h3.connection.events==='open'",timeout=15000)
                current=await page.evaluate('h3.session')
                assert not sid or current==sid
                sid=current
                log(label,b.version,sid,await page.evaluate('h3.build'))
                assert await page.evaluate("h3.build==='20261216-resume2' && localStorage.getItem('h3-einstein-session')===h3.session")
                await page.click('#join')
                await page.wait_for_function("h3.active && h3.connection.voice==='open' && h3.voiceStats.sent>2",timeout=15000)
                log('joined',await page.evaluate('h3.connection'))
                await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='input_submit'&&m.source==='microphone')",timeout=15000)
                await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='revision_sync' && m.source!=='call_attach' && m.next>0)",timeout=15000)
                log('speech',await page.locator('#transcript').text_content())
                await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='speech_end'&&m.sequence || m.name==='backend_failure' || m.name==='hangup')",timeout=65000)
                log('playback',await page.evaluate("callDiagnostics.marks.filter(m=>['speech_end','first_sound','backend_failure','hangup'].includes(m.name)).map(m=>[m.name,m.sequence,m.reason])"))
                assert not errors,errors
                assert await page.evaluate("h3.active && h3.connection.status==='online' && h3.connection.voice==='open' && !callDiagnostics.marks.some(m=>['hangup','backend_failure'].includes(m.name))")
                log('PASS',label,'voice input and video reply completed')
                await page.click('#hangup')
                await page.wait_for_function('!h3.session')
                await page.close()
                await asyncio.sleep(3)
                r=await api.get('/api/sessions/'+sid+'?lite=1')
                log('deliberately closed snapshot',r.status_code)
                assert r.status_code==410
        finally:
            await b.close()
            if sid:
                await api.delete('/api/sessions/'+sid)
            log('done')
if __name__=='__main__' and '--live' in sys.argv:asyncio.run(main())
