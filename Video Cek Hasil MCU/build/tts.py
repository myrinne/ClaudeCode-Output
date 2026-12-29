# uv run --with edge-tts python tts.py  -> audio/<voice>/<scene>.mp3 (sends only the public script text)
import asyncio,json,pathlib,edge_tts
V={'gadis':('id-ID-GadisNeural','+12%','+12Hz'),'ava':('en-US-AvaMultilingualNeural','-4%','+0Hz')}
async def one(sem,n,k,t):
    v,r,p=V[n];o=pathlib.Path('audio')/n;o.mkdir(parents=True,exist_ok=True);f=o/f'{k}.mp3';ok=o/f'{k}.txt'
    if ok.exists() and ok.read_text(encoding='utf-8')==f'{V[n]}{t}': return
    for i in range(6):
        try:
            async with sem: await asyncio.wait_for(edge_tts.Communicate(t,v,rate=r,pitch=p).save(str(f)),20)
            ok.write_text(f'{V[n]}{t}',encoding='utf-8');return
        except Exception as e: err=e;await asyncio.sleep(1+i)
    print('GAGAL',n,k,type(err).__name__)
async def main():
    s=asyncio.Semaphore(3);await asyncio.gather(*[one(s,n,k,t) for n in V for k,t in json.load(open('naskah.json',encoding='utf-8'))])
asyncio.run(main())
