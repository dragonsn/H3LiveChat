"""Offline Chrome checks for the shared call tools. Use H3_TOOLBAR_TEST=1."""
from unittest.mock import patch

from app.version import VERSION


async def gesture(page, handle, dx, dy, touch):
    r = await page.locator(handle).bounding_box()
    x, y = r['x'] + r['width']/2, r['y'] + r['height']/2
    if touch:
        cdp = await page.context.new_cdp_session(page)
        try:
            for event, points in [('touchStart', [dict(x=x, y=y)]),
                                  ('touchMove', [dict(x=x+dx, y=y+dy)]), ('touchEnd', [])]:
                await cdp.send('Input.dispatchTouchEvent', dict(type=event, touchPoints=points))
        finally:
            await cdp.detach()
    else:
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x+dx, y+dy, steps=8)
        await page.mouse.up()
    await page.wait_for_timeout(150)


async def geometry(page):
    return await page.evaluate("""() => {
      const ids=['callTools','perfPanel','characterButton','directorCast','productionTools',
                 'chat','takeStatus','joinForm','language','connection','callStatus','accountMenu'];
      if(document.getElementById('overlay'))ids.push('mute','stop','hangup');
      const boxes={}, errors=[];
      const rect=el=>el.getBoundingClientRect();
      for(const id of ids) {
        const el=document.getElementById(id);
        if(!el)continue;
        const r=rect(el);
        if(!r.width||!r.height)continue;
        boxes[id]=[r.x,r.y,r.width,r.height];
        if(['perfPanel','callTools'].includes(id) &&
           (r.left<0||r.top<0||r.right>innerWidth+1||r.bottom>innerHeight+1))errors.push(id+' outside');
      }
      for(const id of ['callTools','perfPanel']){
        if(!boxes[id])continue;
        const [x,y,w,h]=boxes[id];
        for(const [k,[a,b,c,d]] of Object.entries(boxes)){
          if(id==='callTools' && callTools.contains(document.getElementById(k)))continue;
          if(id!==k && a<x+w-.1 && x<a+c-.1 && b<y+h-.1 && y<b+d-.1)errors.push(id+' vs '+k);
        }
      }
      const bar=rect(callTools);
      if(boxes.mute && boxes.hangup){
        for(const id of ['mute','stop','hangup']){
          if(!boxes[id])continue;
          const el=document.getElementById(id),r=rect(el);
          const edge=id==='mute'?r.left:innerWidth-r.right;
          if(edge<0 || edge>(id==='stop'?100:40) || r.bottom>innerHeight || r.bottom<innerHeight-60 ||
             !el.title || el.title!==el.getAttribute('aria-label') ||
             document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)!==el)errors.push(id+' corner or label');
        }
      }
      for(const el of callTools.querySelectorAll('button')){
        const r=rect(el);
        if(!r.width||!r.height)continue;
        const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
        if(!el.title||!el.getAttribute('aria-label')||!el.contains(hit)||r.x<bar.x||r.right>bar.right)
          errors.push(el.id+' hit or label');
      }
      return {boxes,errors};
    }""")


async def exercise_tools(page, layout, capture, issues, requests):
    mode = page.locator('#performanceMode')
    rows = []
    assert await page.locator('#callStatus #appVersion').inner_text() == 'v'+VERSION
    assert await page.locator('#appVersion').count() == 1
    assert await page.locator('#callTools #stageFullscreen').is_visible()
    await page.tap('#appVersion')
    assert VERSION in await page.inner_text('#toolHint')
    r=await mode.bounding_box()
    cdp=await page.context.new_cdp_session(page)
    try:
        await cdp.send('Input.dispatchTouchEvent',dict(type='touchStart',touchPoints=[
            dict(x=r['x']+12,y=r['y']+14)]))
        await page.wait_for_timeout(560)
        assert await page.inner_text('#toolHint')==await mode.get_attribute('title')
        await cdp.send('Input.dispatchTouchEvent',dict(type='touchEnd',touchPoints=[]))
        await page.wait_for_timeout(150)
        assert await mode.get_attribute('data-mode')=='dialogue'
    finally:
        await cdp.detach()
    await page.wait_for_selector('#toolHint',state='hidden')
    for name in ('dialogue','director','game','dialogue'):
        if rows:
            with patch('app.recordings.queue_root'):
                await mode.click()
                await page.wait_for_selector(f'#performanceMode[data-mode={name}]')
        assert await mode.get_attribute('data-mode') == name
        assert await page.is_visible(f'#performanceMode + svg[data-icon={name}]')
        if len(rows) == 9:
            break
        for width, height in ((1280,900),(390,844),(844,390)):
            await page.set_viewport_size(dict(width=width,height=height))
            await page.evaluate('scrollTo(0,0)')
            await page.wait_for_timeout(160)
            prefix=f'{name}-{width}'
            await capture(prefix)
            check=await geometry(page)
            assert not check['errors'], (layout,prefix,check)
            await page.click('#perfToggle')
            await page.wait_for_selector('#perfPanel')
            await page.evaluate("""() => {
              for(let i=1;i<=6;i++)h3Perf({event:'segment',sequence:i,role:'speech',revision:4,
                at:Date.now()/1000,text:'Metric sample',perf:{total_s:1,render_s:.75,
                gpu_util_avg:72,gpu_util_peak:89,gpu_mem_peak_mb:8192}},h3.session);
            }""")
            await page.wait_for_timeout(150)
            await capture(prefix+'-perf')
            panel=await geometry(page)
            assert not panel['errors'],(layout,prefix,panel)
            assert await page.locator('#perfPanel article').count()==6
            assert '72%' in await page.inner_text('#perfPanel summary')
            await page.click('#perfToggle')
            await page.wait_for_selector('#perfPanel',state='hidden')
            rows.append(dict(mode=name,width=width,initial=check,performance=panel))
    assert sum(r.endswith('/performance-mode') for r in requests)==3
    interactions=[]
    for width, height in ((1280,900),(390,844)):
        touch=width==390
        await page.set_viewport_size(dict(width=width,height=height))
        await page.wait_for_timeout(150)
        async def press(selector):
            if touch:
                await page.tap(selector)
            else:
                await page.click(selector)
            await page.wait_for_timeout(110)
        start=await geometry(page)
        await gesture(page,'#toolsGrip',10,320,touch)
        moved=await geometry(page)
        await capture(f'{width}-moved')
        assert moved['boxes']['callTools'][1]>start['boxes']['callTools'][1]+40, moved
        assert not moved['errors'], moved
        await press('#toolsGrip')
        await capture(f'{width}-folded')
        assert await page.is_hidden('#performanceMode') and await page.is_visible('#appVersion')
        await press('#toolsGrip')
        assert await mode.is_visible()
        await press('#perfToggle')
        await capture(f'{width}-before-resize')
        before=await geometry(page)
        await gesture(page,'#perfGrip',-58,60,touch)
        after=await geometry(page)
        await capture(f'{width}-perf-moved')
        assert after['boxes']['perfPanel'][:2]!=before['boxes']['perfPanel'][:2], (before,after)
        await gesture(page,'#perfResize',-46,-55,touch)
        resized=await geometry(page)
        await capture(f'{width}-resized')
        assert not resized['errors'],resized
        assert all(a-b>26 for a,b in zip(after['boxes']['perfPanel'][2:],resized['boxes']['perfPanel'][2:])),resized
        await page.evaluate("perfPanel.scrollTop=80")
        assert await page.evaluate('perfPanel.scrollTop>0')
        await press('#perfPanel summary')
        assert not await page.evaluate('perfPanel.open')
        await press('#perfPanel summary')
        assert await page.evaluate('perfPanel.open')
        await page.evaluate("""h3Perf({event:'segment',sequence:123,revision:5,role:'speech',
            text:'After resize',perf:{total_s:2,gpu_util_avg:86}},h3.session)""")
        assert '86%' in await page.inner_text('#perfPanel summary')
        assert '#123' in await page.inner_text('#perfPanel article')
        await press('#perfToggle')
        await press('#libraryButton')
        await page.wait_for_selector('#libraryChooser[open]')
        await page.keyboard.press('Escape')
        if layout=='v2':
            await press('#gear')
            await page.wait_for_selector('#settings[open]')
            if not await page.locator('#historyPanel').evaluate('e=>e.open'):
                await press('#historyPanel summary')
            await page.wait_for_selector('#historyPanel #hdRecord')
            await press('#historyPanel #openFilms')
            await page.wait_for_selector('#films[open]')
            await press('#closeFilms')
            await page.click('#closeSettings')
            await page.wait_for_selector('#activityHud .hudHead #hdRecord')
        await press('#stageFullscreen')
        await page.wait_for_selector('html.stage-only',state='attached')
        assert await page.is_hidden('#stageActions') and await page.is_hidden('#appVersion')
        if layout=='v2':
            fullscreen=await geometry(page)
            assert {'mute','hangup'} <= fullscreen['boxes'].keys() and not fullscreen['errors'],fullscreen
        await capture(f'{width}-fullscreen')
        await page.click('#scene')
        await page.wait_for_selector('#callTools #stageFullscreen')
        await page.wait_for_selector('#callStatus > #appVersion')
        await page.wait_for_timeout(180)
        assert not (await geometry(page))['errors']
        interactions.append(dict(width=width,touch=touch,start=start,moved=moved,before=before,after=after,resized=resized))
    # Revisit two different viewports to load their saved coordinates and dimensions.
    for row in interactions:
        width=row['width']
        await page.set_viewport_size(dict(width=width,height=900 if width==1280 else 844))
        await page.wait_for_timeout(180)
        await page.click('#perfToggle')
        await page.wait_for_timeout(160)
        saved=await geometry(page)
        for k in ('callTools','perfPanel'):
            assert all(abs(a-b)<2 for a,b in zip(saved['boxes'][k],row['resized']['boxes'][k])),(saved,row['resized'])
        await page.click('#perfToggle')
    # A damaged desktop preference must not put controls outside the viewport.
    await page.evaluate("""layout=>{
      localStorage.setItem('h3.tools.'+layout+'.desktop',JSON.stringify(
        {bar:[99999,-1],panel:['NaN',200],size:[-1,0]}));
    }""",layout)
    await page.set_viewport_size(dict(width=1280,height=900))
    await page.wait_for_timeout(170)
    await page.click('#perfToggle')
    await page.wait_for_timeout(150)
    reset=await geometry(page)
    assert not reset['errors'] and reset['boxes']['callTools'][1]<60,reset
    await gesture(page,'#perfGrip',-1500,-1000,False)
    boundary=await geometry(page)
    assert not boundary['errors'],boundary
    await page.click('#perfToggle')
    await gesture(page,'#toolsGrip',1350,930,False)
    edge=await geometry(page)
    assert not edge['errors'],edge
    assert not issues,issues
    return dict(layout=layout,checks=rows,interactions=interactions,reset=reset,
                boundary=boundary,edge=edge,errors=issues)
