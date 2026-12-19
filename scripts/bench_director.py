import asyncio,json,sys,time
from pathlib import Path
from app import director

async def main():
 rows=[]
 cases=[('换红色上衣','好的，我换上红色上衣。'),('拉近一点','镜头拉近，我看着你。'),('请说：“我现在跳一下，让你看见我的好心情。”','我现在跳一下，让你看见我的好心情。')]
 for n in range(3):
  for user,spoken in cases:
   d,t=await director.parse(user,[],[],spoken,'http://127.0.0.1:8871/v1');rows.append(dict(user=user,repeat=n,output=d,**t));print(user,n,round(t['parse_s'],4),flush=True)
 await director.close();Path(sys.argv[1]).write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8')
asyncio.run(main())
