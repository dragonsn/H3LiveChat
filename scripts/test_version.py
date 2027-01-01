"""Release checks. Set H3_VERSION_TEST=1 in the loopback browser harness for layout checks."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.version import VERSION


class ReleaseTest(unittest.TestCase):
    def test_build_sync(self):
        from scripts import sync_version
        with TemporaryDirectory() as tmp, patch.object(sync_version, 'VERSION', '2.3.4.56'):
            root = Path(tmp)
            for name in ('index.html', 'v2.html'):
                (root / name).write_bytes(b'<span id="appVersion">v2.3.4.55</span>\r\n')
            sync_version.sync(root)
            sync_version.sync(root)
            for name in ('index.html', 'v2.html'):
                self.assertEqual((root / name).read_bytes(), b'<span id="appVersion">v2.3.4.56</span>\r\n')

    def test_read_only_version(self):
        from app.server import app
        client = TestClient(app)  # No lifespan hooks or engine startup.
        self.assertRegex(VERSION, r'^\d+(?:\.\d+){3}$')
        response = client.get('/api/version')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'version': VERSION})
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(client.post('/api/version').status_code, 405)

    def test_shipped_fallbacks(self):
        from app.server import app
        client = TestClient(app)
        for path in ('/', '/v2/'):
            html = client.get(path).text
            self.assertEqual(re.findall(r'id="appVersion"[^>]*>([^<]+)', html), ['v' + VERSION])
            for asset in ('/static/version.css', '/static/version.js', '/static/toolbar.js', '/static/toolbar.css'):
                self.assertIn(asset, html)
                self.assertEqual(client.get(asset).status_code, 200)



async def check_status(page, expected=None):
    """Measure the shared status row and its neighbors on the rendered page."""
    await page.wait_for_selector('#callStatus > #appVersion')
    await page.evaluate('() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
    info = await page.locator('#callStatus').evaluate("""row=>{
      const rect=e=>e.getBoundingClientRect(), b=rect(row);
      const ids=['connection','roleName','phase','appVersion'];
      const parts=ids.map(id=>row.querySelector('#'+id)), bad=[];
      let end=b.left;
      for(const el of parts){
        const r=rect(el);
        if(!r.width||r.left<end-.5||r.right>b.right+1||r.top<b.top-1||r.bottom>b.bottom+1)
          bad.push(el.id);
        end=r.right;
      }
      for(const icon of document.querySelectorAll('#callTools .toolSlot svg')){
        const slot=rect(icon.parentElement), r=rect(icon);
        if(r.width&&(r.left<slot.left-.5||r.right>slot.right+.5))bad.push(icon.dataset.icon);
      }
      const [,name,,badge]=parts;
      if(document.querySelectorAll('#appVersion').length!==1||badge.closest('#callTools')||
          badge.scrollWidth>badge.clientWidth+1||Math.abs(end-b.right)>1||b.right>innerWidth+1||
          b.left<0||b.height>26||!name.textContent.trim())bad.push('row');
      for(const el of document.querySelectorAll(
        '#callTools,#accountMenu,#productionTools,#takeStatus,#activityHud,#directorCast,#perfFloat,#join')){
        const r=rect(el);
        if(!r.width||!r.height||getComputedStyle(el).visibility==='hidden')continue;
        if(r.left<b.right&&r.right>b.left&&r.top<b.bottom&&r.bottom>b.top)bad.push(el.id);
        if(el.id==='activityHud'&&b.bottom>r.top)bad.push('HUD above status');
      }
      return {bad,version:badge.textContent,lead:name.textContent,title:name.title,
        ellipsis:name.scrollWidth>name.clientWidth&&getComputedStyle(name).textOverflow==='ellipsis',
        row:[b.x,b.y,b.width,b.height].map(Math.round)};
    }""")
    assert not info['bad'] and info['version']=='v'+VERSION, info
    assert info['title']==info['lead'], info
    if expected is not None:
        assert info['lead']==expected, (expected,info)
    return info


async def check_badge(page, layout, capture, requests, issues, session):
    from scripts.check_toolbar import geometry
    badge = page.locator('#appVersion')
    assert await page.locator('#callStatus #appVersion').count() == 1
    mode = page.locator('#performanceMode')
    checks = []
    for name in ('dialogue', 'director', 'game'):
        if name != 'dialogue':
            with patch('app.recordings.queue_root'):
                await mode.click()
                await page.wait_for_selector(f'#performanceMode[data-mode={name}]')
        assert await mode.get_attribute('data-mode') == name
        for width, height in ((1280, 900), (390, 844), (320, 568)):
            await page.set_viewport_size(dict(width=width, height=height))
            for lang in ('en', 'ja', 'ko', 'zh'):
                # The client's periodic snapshot must agree with the layout under test.
                session.language = session.ui_language = lang
                await page.evaluate("lang => { callUI.setLanguage(lang, lang); scrollTo(0, 0) }", lang)
                await page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                if name == 'director' and lang == 'zh':
                    await page.wait_for_function("document.querySelector('#regenerateTake').textContent.includes('\\u91cd\\u65b0')")
                assert await page.evaluate('document.documentElement.lang') == ('zh-CN' if lang == 'zh' else lang)
                assert await badge.inner_text() == 'v' + VERSION
                assert await badge.get_attribute('title') == 'H3LiveChat \u7248\u672c'
                metrics = await badge.evaluate("""el => {
                  const b = el.getBoundingClientRect();
                  const overlap = [...document.querySelectorAll(
                    'button,select,header h1,.mark,#connection,#roleName,#phase,#takeStatus,#directorCast,#callTools'
                  )].filter(node => {
                    const r = node.getBoundingClientRect();
                    return r.width && r.height && r.left < b.right && r.right > b.left &&
                      r.top < b.bottom && r.bottom > b.top;
                  }).map(n => n.id || n.className || n.tagName);
                  const picker = document.querySelector('#characterButton')?.getBoundingClientRect();
                  const take = document.querySelector('#takeStatus')?.getBoundingClientRect();
                  if (el.closest('#overlay') && picker?.height && take?.height &&
                      picker.right > take.left && picker.bottom > take.top) overlap.push('picker vs take');
                  return {x:b.x, y:b.y, width:b.width, height:b.height, overlap,
                    visible:document.elementFromPoint(b.x+b.width/2, b.y+b.height/2) === el};
                }""")
                status = await check_status(page)
                tools = await geometry(page)
                assert not tools['errors'], (layout, name, width, lang, tools)
                row = dict(mode=name, width=width, lang=lang, status=status, badge=metrics, toolbar=tools['boxes']['callTools'])
                if lang == 'zh':
                    await capture(f'{name}-{width}-{lang}')
                assert metrics['visible'] and not metrics['overlap'], row
                assert 0 <= metrics['x'] <= width - metrics['width'] + 1 and 0 <= metrics['y'] < height / 2, row
                checks.append(row)
    assert requests.count('/api/version') == 1
    # Challenge the actual script with a failed lookup and a newer valid server build.
    script = await page.evaluate("async () => (await fetch('/static/version.js')).text()")
    for code, value in ((503, '9.9.9.9'), (200, 'invalid'), (200, '1.2.3.45')):
        await page.route('**/api/version', lambda route: route.fulfill(status=code, json={'version':value}), times=1)
        await page.evaluate(script)
        assert await badge.inner_text() == 'v' + (value if value == '1.2.3.45' else VERSION)
    assert not issues, issues
    return dict(layout=layout, checks=checks)
