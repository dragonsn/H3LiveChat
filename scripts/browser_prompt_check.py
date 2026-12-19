import asyncio,json
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run'])
  c=await b.new_context(viewport={'width':1440,'height':1100})
  async def local(route):
   u=urlparse(route.request.url)
   if u.hostname=='127.0.0.1' and u.port in (8870,8871):await route.continue_()
   else:await route.abort()
  await c.route('**/*',local);page=await c.new_page()
  await page.goto('http://127.0.0.1:8870/',wait_until='networkidle')
  prompt='神情平静，少点头，用简短的句子回答。'
  await page.locator('#prompt').fill(prompt);await page.get_by_role('button',name='应用到下一段').click()
  await page.locator('#change-state').filter(has_text='已应用').wait_for()
  assert await page.locator('#after').inner_text()==prompt
  sid=await page.evaluate('h3.session');s=await(await c.request.get(f'http://127.0.0.1:8870/api/sessions/{sid}')).json()
  s['prompt']=[e['after']['prompt'] for e in s['events'] if e['event']=='settings'][-1]
  assert s['prompt']==prompt
  await page.screenshot(path=str(ROOT/'evidence/ui-prompt-edit.png'),full_page=True)
  (ROOT/'evidence/ui-prompt-check.json').write_text(json.dumps({'session':sid,'revision':s['revision'],'before':await page.locator('#before').inner_text(),'after':prompt,'server_prompt':s['prompt']},ensure_ascii=False,indent=2),encoding='utf-8')
  await page.get_by_role('button',name='结束本次对话').click();await c.close();await b.close();print('Prompt UI and server revision verified')
asyncio.run(main())
