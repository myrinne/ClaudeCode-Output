# uv run --no-project --with edge-tts python tts.py -> audio/gadis/<scene>.mp3 + .json (waktu tiap kata)
import asyncio,json,pathlib,edge_tts
V=('id-ID-GadisNeural','+8%','+0Hz');O=pathlib.Path('audio/gadis');O.mkdir(parents=True,exist_ok=True)
async def one(sem,k,t):
    ok=O/f'{k}.txt';key=f'{V}{t}'
    if ok.exists() and ok.read_text(encoding='utf-8')==key: return
    for i in range(6):
        try:
            async with sem,asyncio.timeout(25):
                b=b'';w=[]
                async for c in edge_tts.Communicate(t,V[0],rate=V[1],pitch=V[2],boundary='WordBoundary').stream():
                    if c['type']=='audio': b+=c['data']
                    elif c['type']=='WordBoundary': w.append([c['offset']/1e7,c['duration']/1e7,c['text']])
            (O/f'{k}.mp3').write_bytes(b);(O/f'{k}.json').write_text(json.dumps(w,ensure_ascii=False),encoding='utf-8');ok.write_text(key,encoding='utf-8');return
        except Exception as e: err=e;await asyncio.sleep(1+i)
    print('GAGAL',k,repr(err))
async def main():
    s=asyncio.Semaphore(3);await asyncio.gather(*[one(s,k,t) for k,t in json.load(open('naskah.json',encoding='utf-8'))])
asyncio.run(main())
