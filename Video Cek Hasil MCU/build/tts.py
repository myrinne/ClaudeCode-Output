# naskah.json: [adegan, teks subtitle, ucapan (bila beda: ejaan lafal, atau potongan [teks, laju, nada, potong sebelum kata])]
# uv run --no-project --with edge-tts python tts.py -> audio/gadis/<scene>.mp3 + .json (waktu tiap kata)
import asyncio,json,pathlib,edge_tts
V=('id-ID-GadisNeural','+8%','+0Hz');O=pathlib.Path('audio/gadis');O.mkdir(parents=True,exist_ok=True)
async def one(sem,k,t,r=V[1],p=V[2]):
    ok=O/f'{k}.txt';key=f'{V[0]}{r}{p}{t}'
    if ok.exists() and ok.read_text(encoding='utf-8')==key: return
    for i in range(6):
        try:
            async with sem,asyncio.timeout(25):
                b=b'';w=[]
                async for c in edge_tts.Communicate(t,V[0],rate=r,pitch=p,boundary='WordBoundary').stream():
                    if c['type']=='audio': b+=c['data']
                    elif c['type']=='WordBoundary': w.append([c['offset']/1e7,c['duration']/1e7,c['text']])
            (O/f'{k}.mp3').write_bytes(b);(O/f'{k}.json').write_text(json.dumps(w,ensure_ascii=False),encoding='utf-8');ok.write_text(key,encoding='utf-8');return
        except Exception as e: err=e;await asyncio.sleep(1+i)
    print('GAGAL',k,repr(err))
async def main():
    s=asyncio.Semaphore(3);J=[]
    for k,t,*u in json.load(open('naskah.json',encoding='utf-8')):
        u=u[0] if u else t
        J+=[one(s,k,u)] if isinstance(u,str) else [one(s,f'{k}_{i}',x[0],x[1],x[2]) for i,x in enumerate(u)]
    await asyncio.gather(*J)
asyncio.run(main())
