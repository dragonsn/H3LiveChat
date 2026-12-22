"""Exercise settings.js in local Chrome. Intercept all HTTP and save only to a temporary config."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(os.environ.get('H3_TEST_RELEASE', ROOT))
sys.path.insert(0,str(SRC))
from app import engine


def run(template='index.html'):
    writes = []
    errors = []
    def route(req):
        url = urlsplit(req.request.url)
        path = url.path
        assert url.hostname == 'settings.test'
        if path == '/':
            return req.fulfill(path=SRC/'static'/template)
        if path in ('/static/settings.js','/static/i18n.js','/static/app.css'):
            return req.fulfill(path=SRC/path[1:])
        if path == '/api/engine/loras':
            return req.fulfill(json=dict(count=0,scanned=[],missing=[],source='fixture'))
        if path == '/api/engine/generation':
            return req.fulfill(json=engine.generation_status(True))
        if path == '/api/engine':
            return req.fulfill(json=engine.status())
        if path == '/api/engine/config':
            data = req.request.post_data_json
            writes.append(data)
            cfg = engine.public_config(engine.save(data))
            return req.fulfill(json=dict(config=cfg,status=engine.status()))
        return req.fulfill(status=204)

    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        conf = Path(tmp)/'engine.json'
        cfg = dict(engine.DEFAULTS,steps=6,debug=dict(steps=8,spark='off'),spark='on')
        conf.write_text(json.dumps(cfg))
        health = dict(ready=True, dwd_single_pass=os.getenv('H3_DWD') == '1')
        with patch.object(engine,'CONF',conf), patch.object(engine,'health',return_value=health), \
                patch.object(engine,'pid_on_port',return_value=5678),patch.object(engine.loras,'suggestions',return_value=[]):
            engine.activate(cfg)
            browser = pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu'])
            page = browser.new_page(viewport=dict(width=375,height=812))
            page.set_default_timeout(6000)
            page.on('pageerror', lambda exc:errors.append(str(exc)))
            page.route('**/*',route)
            page.goto('http://settings.test/')
            if template == 'v2.html':
                page.locator('#gear').click()
            page.locator('#debugPanel summary').click()
            if os.getenv('H3_DWD') == '1':
                page.locator('#enginePanel summary').click()
                page.wait_for_function("document.querySelector('#dbgSampler').value==='piflow'")
                assert page.locator('#dbgSteps').get_attribute('placeholder')=='2'
                for field in ('dbgSampler','dbgSteps','dbgCfg','dbgAnchor','engDecoder','engVae','engSpark','loraAdd'):
                    assert page.locator('#'+field).is_disabled(),field
                assert page.locator('#dbgCrfPreset').is_enabled()
                for code in ('en','ko','ja','zh'):
                    page.evaluate('code=>window.callUI.setLanguage(code,code)',code)
                    for panel in ('debugPanel','enginePanel'):
                        section=page.locator('#'+panel)
                        assert 'DWD' in section.inner_text() and '12/3' in section.inner_text()
                        assert section.evaluate('p=>p.scrollWidth<=p.clientWidth+1'),panel
                assert not errors,errors
                browser.close()
                print('PASS DWD settings, locked options and four locales at 375 px')
                return
            page.wait_for_function("document.querySelector('#dbgSteps').value==='8'")
            assert page.input_value('#dbgPromptVersion') == 'v2'
            with page.expect_response('**/api/engine/config'):
                page.select_option('#dbgPromptVersion', 'v1')
            assert engine.load()['debug']['prompt_version'] == 'v1'
            page.reload()
            if template == 'v2.html':
                page.locator('#gear').click()
            page.locator('#debugPanel summary').click()
            page.wait_for_function("document.querySelector('#dbgPromptVersion').value==='v1'")
            with page.expect_response('**/api/engine/config'):
                page.select_option('#dbgPromptVersion', 'v2')
            assert engine.load()['debug']['prompt_version'] == 'v2'
            # The selected clip can predate the most recent settings change.
            prompt = 'integrated_multimodal_description: [Shot 1] ' + 'detail ' * 1600 + '\n\nnon_diegetic_music: N/A'
            page.evaluate("""prompt => {
                const director_prompt = {prompt, prompt_version:'v2', prompt_format:'base'};
                window.h3 = {session:'test', connection:{status:'closed'}, player:{current:{item:{director_prompt}}}};
                document.querySelector('#promptPanel').open = true;
            }""", prompt)
            page.wait_for_function("document.querySelector('#lpFormat').textContent.includes('v2')")
            assert page.input_value('#lastPrompt') == prompt
            page.evaluate("document.querySelector('#promptPanel').open = false")
            writes.clear()
            assert not page.locator('#debugPanel :is(input,select)[id*=Spark]').count()
            assert page.locator('#dbgSteps').get_attribute('placeholder')=='6'
            for code,source in [('en','Startup settings'),('ko','시작 설정'),('ja','起動設定'),('zh','启动设置')]:
                page.evaluate('code=>window.callUI.setLanguage(code,code)',code)
                if code == 'en':
                    assert 'Original' in page.locator('#dbgPromptVersion').text_content()
                if template == 'v2.html':
                    assert page.locator('#debugPanel').evaluate('p=>p.scrollWidth<=p.clientWidth+1')
                    continue
                status=page.locator('#dbgSparkStatus').inner_text()
                print(code,status)
                assert source in status and 'Spark ON' in status and '4096' in status
            print('PASS', template, 'prompt version, saved reload, full viewer text and locales')
            if template == 'v2.html':
                assert not errors, errors
                browser.close()
                return
            page.locator('#enginePanel summary').click()
            assert [page.input_value('#eng'+k) for k in ('Spark','Rows','Topk','Warm')]==['on','4096','0.2','0.2']
            page.select_option('#engSpark','off')
            page.wait_for_function("document.querySelector('#dbgSparkStatus').textContent.includes('待重启')")
            assert 'Spark ON' in page.inner_text('#engSparkStatus')
            page.fill('#dbgSteps','7')
            page.locator('#dbgSteps').press('Tab')
            page.wait_for_function("document.querySelector('#dbgStatus').textContent.includes('已保存')")
            assert writes[0]=={'spark':'off'} and writes[1]['debug']=={'steps':'7','prompt_version':'v2','output_volume':50},writes
            assert engine.load()['debug']==dict(steps=7,spark='off',output_volume=50,prompt_version='v2')
            engine.activate(engine.load())
            page.locator('#debugPanel summary').click()
            page.locator('#debugPanel summary').click()
            page.wait_for_function("document.querySelector('#dbgSparkStatus').textContent.includes('Spark OFF')")
            for width in [375,1280]:
                page.set_viewport_size(dict(width=width,height=900))
                for panel in ('debugPanel','enginePanel'):
                    assert page.locator('#'+panel).evaluate('p=>p.scrollWidth<=p.clientWidth+1'),panel
            assert not errors,errors
            print('PASS startup-only Spark, pending vs active, steps, saved legacy config, 375/1280 px')
            browser.close()

if __name__=='__main__':
    run()
    if os.getenv('H3_DWD') != '1':
        run('v2.html')
