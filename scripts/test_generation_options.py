"""Exercise settings autosave, validation and reset with an isolated ASGI application."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
SRC=Path(os.getenv('H3_TEST_RELEASE', ROOT))
os.environ.update(H3_HANDOFF='latent',H3_TELA_URL='http://127.0.0.1:1')
sys.path.insert(0,str(SRC))
from app import engine, server


def run():
    with tempfile.TemporaryDirectory() as tmp, patch.object(engine,'CONF',Path(tmp)/'engine.json'), \
            patch.object(engine,'health',return_value={'ready':True}), patch.object(engine,'pid_on_port',return_value=1), \
            patch.object(engine.loras,'suggestions',return_value=[]), patch.object(server.lifecycle,'stop_owned'), \
            patch.object(engine,'start',side_effect=engine.activate), patch.dict(engine.DEFAULTS,comfyui_path=tmp,video_decoder='standard'), sync_playwright() as pw:
        (Path(tmp)/'models/loras').mkdir(parents=True)
        turbo = (Path(tmp)/'models/loras/turbo.safetensors').resolve()
        turbo.touch()
        engine.DEFAULTS['loras'] = [dict(path=turbo.as_posix(), strength=1, mode='fold')]
        client=TestClient(server.app)
        base=dict(steps=7,sampler='euler_ancestral',step_cache='tea',ref_cache='on')
        cfg=engine.save(dict(**base,anchor=dict(enabled=True,strength=.33)))
        engine.activate(cfg)
        expect=dict(**base,crf=27,cfg=1.)
        assert engine.generation_options(dict.fromkeys(engine.DEBUG_KEYS,''))==expect
        path='/api/engine/config'
        saved=engine.CONF.read_bytes()
        for bad in [-1,52,20.5,False,'garbage','-1','51.1',[],{}]:
            resp=client.post(path,json={'debug':{'crf':bad}})
            assert resp.status_code==422 and engine.CONF.read_bytes()==saved,bad
        for bad in [dict(swiglu_quant='auto'),dict(cfg='nan'),dict(cfg=-1),{'prompt-neg':1}]:
            assert client.post(path,json={'debug':bad}).status_code==422
        for bad in [4,61,60.1,False,'5.5','-1',[],{}]:
            resp=client.post(path,json={'debug':{'world_cutscene_seconds':bad}})
            assert resp.status_code==422 and engine.CONF.read_bytes()==saved,bad
        print('PASS fallback, API validation and atomic rejection')
        errors=[]
        writes=[]
        def route(r):
            request=r.request
            url=urlsplit(request.url)
            assert url.hostname=='generation.test'
            if url.path=='/':
                return r.fulfill(path=SRC/'static/index.html')
            if url.path in ('/static/settings.js','/static/i18n.js','/static/app.css'):
                return r.fulfill(path=SRC/url.path[1:])
            if url.path=='/api/engine/loras':
                return r.fulfill(json=dict(count=0,scanned=[],missing=[],source='fixture'))
            if url.path.startswith('/api/engine'):
                if request.method=='POST':
                    writes.append((url.path,request.post_data_json))
                    resp=client.post(url.path,json=request.post_data_json)
                else:resp=client.get(url.path)
                return r.fulfill(status=resp.status_code,json=resp.json())
            return r.fulfill(status=204)
        browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu'])
        page=browser.new_page(viewport=dict(width=375,height=880))
        page.set_default_timeout(6000)
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('**/*',route)
        page.goto('http://generation.test/')
        page.click('#debugPanel summary')
        page.click('#enginePanel summary')
        page.wait_for_function("document.querySelector('#dbgSteps').placeholder==='7'")
        assert not page.locator('#engStep,#engRef,#engSteps,#engSampler').count()
        assert page.input_value('#dbgCrfPreset')=='27' and page.is_hidden('#dbgCrf')
        for width in (375,1280):
            page.set_viewport_size(dict(width=width,height=880))
            for lang in ('en','ja','ko','zh'):
                page.evaluate('code=>window.callUI.setLanguage(code,code)',lang)
                if lang in ('en','zh'):
                    label=page.locator('label:has(#dbgRtx)').inner_text()
                    assert ('RTX upscaling' if lang=='en' else 'RTX 超分') in label, label
                for panel in ('debugPanel','enginePanel'):
                    assert page.locator('#'+panel).evaluate('p=>p.scrollWidth<=p.clientWidth+1'),(lang,width,panel)
        page.set_viewport_size(dict(width=375,height=920))
        if os.getenv('H3_UI_EVIDENCE'):
            page.locator('#debugPanel').screenshot(path=str(Path(os.environ['H3_UI_EVIDENCE'])/'panel.png'))
        def change(field,value):
            with page.expect_response(lambda resp:resp.url.endswith(path)) as saved:
                if page.locator('#'+field).evaluate("el=>el.tagName==='SELECT'"):
                    page.select_option('#'+field,value)
                else:
                    page.fill('#'+field,value)
                    page.press('#'+field,'Tab')
            assert saved.value.ok,writes[-1]
        assert page.input_value('#engDecoder')=='standard' and page.input_value('#engVae')=='int8'
        for field,value in [('engVae','int8'),('engDecoder','fast8'),('engVae','int4'),('engVae','int8')]:
            change(field,value)
            assert page.is_enabled('#engVae')
            assert engine.load()['video_decoder']==page.input_value('#engDecoder')
            assert engine.load()['vae_dec']==page.input_value('#engVae')
        assert page.input_value('#dbgWorldSeconds')=='30'
        assert page.input_value('#dbgRtx')=='off'
        from app.upscale import MODES
        assert page.locator('#dbgRtx option').evaluate_all('opts=>opts.map(o=>o.value)')==list(MODES)
        for mode in (*MODES, True, False):
            expected = 'ultra' if mode is True else mode or 'off'
            assert engine.validate_debug({'rtx_upscale':mode}).get('rtx_upscale','off')==expected
            assert engine.generation_options({'rtx_upscale':mode})==expect
        for bad in ('on', 'denoise_low', 1, [], {}):
            assert client.post(path,json={'debug':{'rtx_upscale':bad}}).status_code==422
        for legacy, mode in [(True,'ultra'), (False,'off')]:
            assert client.post(path,json={'debug':{'rtx_upscale':legacy}}).status_code==200
            assert engine.load()['debug'].get('rtx_upscale','off')==mode
        with page.expect_response(lambda resp:resp.url.endswith(path)):
            page.select_option('#dbgRtx','dlss_history')
        page.wait_for_function("localStorage.getItem('h3.rtxUpscale')==='dlss_history'")
        assert '下一段生效' in page.inner_text('#dbgStatus')
        assert engine.load()['debug']['rtx_upscale']=='dlss_history'
        assert engine.generation_options(engine.load()['debug'])==expect
        for bad in ('4','61','7.5',''):
            count=len(writes)
            page.fill('#dbgWorldSeconds',bad)
            page.press('#dbgWorldSeconds','Tab')
            assert not page.locator('#dbgWorldSeconds').evaluate('el=>el.validity.valid')
            assert len(writes)==count
        for n in (5,60,17):
            change('dbgWorldSeconds',str(n))
            assert engine.load()['debug']['world_cutscene_seconds']==n
            assert engine.generation_options(engine.load()['debug'])==expect
        page.reload()
        page.wait_for_function("document.querySelector('#dbgWorldSeconds').value==='17'")
        assert page.input_value('#dbgRtx')=='dlss_history'
        assert page.input_value('#engDecoder')=='fast8' and page.input_value('#engVae')=='int8'
        page.locator('#debugPanel:not([open]) summary').click()
        with page.expect_response(lambda resp:resp.url.endswith(path)):
            page.click('#dbgReset')
        assert page.input_value('#dbgWorldSeconds')=='30' and engine.load()['debug']=={'prompt_version':'v2'}
        assert page.input_value('#dbgRtx')=='off'
        page.wait_for_function("localStorage.getItem('h3.rtxUpscale')==='off'")
        print('PASS RTX disabled by default, persisted, excluded from Tela, reset')
        page.click('#enginePanel summary')
        page.evaluate("window.callUI.setLanguage('zh','zh')")
        print('PASS world duration default, 5/60/17, invalid values, reload, reset and isolation from Tela')
        for field,value in [('dbgSteps','5'),('dbgSampler','euler'),('dbgStep','reuse'),('dbgRef','off'),
                            ('dbgSwiglu','off'),('dbgCfg','1.2'),('dbgNegative','blurry')]:
            change(field,value)
        for n in (23,27,20):
            change('dbgCrfPreset',str(n))
            assert engine.generation_options(engine.load()['debug'])['crf']==n
        page.select_option('#dbgCrfPreset','custom')
        for bad in ('52','-1','1.5'):
            count=len(writes)
            page.fill('#dbgCrf',bad)
            page.press('#dbgCrf','Tab')
            assert not page.locator('#dbgCrf').evaluate('el=>el.validity.valid')
            assert len(writes)==count
        for n in (0,51,19):
            change('dbgCrf',str(n))
            assert engine.load()['debug']['crf']==n
        overrides=dict(steps=5,sampler='euler',step_cache='reuse',ref_cache='off',swiglu_quant='off',
                       cfg=1.2,crf=19,prompt_version='v2',output_volume=50,**{'prompt-neg':'blurry'})
        assert engine.load()['debug']==overrides
        with patch.dict(engine.VIDEO_DECODERS, fast8=(turbo, 8, 0)):
            page.click('#engRestart')
            page.wait_for_function("document.querySelector('#engStatus').textContent==='已重启'")
        assert writes[-1][1]['video_decoder']=='fast8' and writes[-1][1]['vae_dec']=='int8'
        assert writes[-1][0].endswith('/restart') and not set(base)&writes[-1][1].keys()
        assert engine.load()['debug']==overrides
        page.reload()
        page.wait_for_function("document.querySelector('#dbgCrf').value==='19'")
        page.locator('#debugPanel:not([open]) summary').click()
        assert page.is_visible('#dbgCrf') and page.input_value('#dbgCrfPreset')=='custom'
        with page.expect_response(lambda resp:resp.url.endswith(path)):
            page.click('#dbgReset')
        assert engine.load()['anchor']==cfg['anchor']
        assert engine.generation_options(engine.load()['debug'])==expect
        change('dbgCrfPreset','23')
        page.click('#enginePanel summary')
        page.evaluate("window.callUI.setLanguage('zh','zh')")
        page.click('#engReset')
        page.wait_for_function("document.querySelector('#engStatus').textContent.includes('已重置')")
        assert engine.load()['debug']=={'prompt_version':'v2'} and page.input_value('#dbgCrfPreset')=='27'
        assert page.input_value('#engDecoder')=='standard' and page.input_value('#engVae')=='int8'
        default_size = str(engine.DEFAULTS['width'])+'x'+str(engine.DEFAULTS['height'])
        assert engine.size()==page.input_value('#engSize')==default_size
        assert engine.generation_options()==dict(steps=4,sampler='euler',step_cache='off',ref_cache='off',crf=27,cfg=1.)
        assert not errors,errors
        print('PASS both panels at 375/1280, four locales, all controls, CRF 0/51/19, presets, restart request, reload and both resets')
        browser.close()

if __name__=='__main__':
    run()
