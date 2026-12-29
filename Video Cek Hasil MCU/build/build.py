# python build.py <gadis|ava> <folder kerja> [shots]   -> ../Cek Hasil MCU - <voice>.mp4 + .srt
import sys,json,subprocess as sp,pathlib,wave,numpy as np,shutil,re,os
from concurrent.futures import ProcessPoolExecutor
v,W=sys.argv[1],pathlib.Path(sys.argv[2]);SR=48000;H=pathlib.Path(__file__).parent.resolve();FPS=30
def ld(f):
    b=sp.run(['ffmpeg','-v','error','-i',str(f),'-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout;return np.frombuffer(b,np.float32).copy()
def timeline():
    N=json.load(open(H/'naskah.json',encoding='utf-8'));T=[];A=[];t=0
    for k,x in N:
        a=ld(H/f'audio/{v}/{k}.mp3');w=np.where(abs(a)>.01)[0];a=a[max(0,w[0]-1000):w[-1]+4000]
        d=len(a)/SR;tot=round((d+.25+(1.6 if k=='out' else .9 if k=='act' else .45))*FPS)/FPS
        T.append(dict(id=k,start=t,dur=tot,voice=d,text=x));A.append(a);t+=tot
    return T,A,t
def html():
    h=(H/'film.html').read_text(encoding='utf-8');h=re.sub(r'@([a-z-]+)@',lambda m:(H/f'assets/{m[1]}.svg').read_text(),h);h=h.replace('assets/',(H/'assets').as_uri()+'/');p=W.parent/'film_b.html';p.write_text(h,encoding='utf-8');return p.resolve().as_uri()
def rend(a):
    url,T,nf,fr,out,shots=a
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b=p.chromium.launch();g=b.new_page(viewport=dict(width=1920,height=1080));g.goto(url);g.evaluate('([a,b])=>init(a,b)',[T,nf])
        if shots:
            for t in fr: g.evaluate('t=>seek(t)',t);g.screenshot(path=f'{out}/{t:06.2f}.png')
            return
        e=sp.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-c:v','mjpeg','-r',str(FPS),'-i','-','-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-c:v','libx264','-preset','fast','-crf','19','-threads','2',out],stdin=sp.PIPE)
        for i in fr: g.evaluate('t=>seek(t)',i/FPS);e.stdin.write(g.screenshot(type='jpeg',quality=94))
        e.stdin.close();e.wait();b.close()
def mix(T,A,tot,out):
    n=int(tot*SR);x=np.zeros(n);fx=np.zeros(n);mu=np.zeros(n);S={k:ld(W.parent/f'sfx/{k}.wav') for k in('click','pop','swish','up','kal')}
    def add(b,s,t,g):
        i=int(t*SR);m=min(len(s),n-i)
        if m>0:b[i:i+m]+=s[:m]*g
    for s,a in zip(T,A):
        add(x,a/np.sqrt((a[abs(a)>.02]**2).mean())*.12,s['start']+.25,1);k=s['id'];f=lambda q:s['start']+.25+q*s['voice']
        if s['start']>0: add(fx,S['swish'],s['start']-.05,.10)
        if k[1:].isdigit(): add(fx,S['pop'],s['start']+.02,.12);add(fx,S['click'],s['start']+min(2.1,s['dur']-.5),.25)
        for q in dict(hook=[.55],why=[.52],read=[.5,.64],act=[.3,.64,.78],out=[.13,.29,.44]).get(k,[]): add(fx,S['pop'],f(q),.12)
        if k=='out': add(fx,S['up'],f(.82),.06)
    # iringan kalimba pelan: C G Am F
    P={m:np.interp(np.arange(0,len(S['kal'])-1,2**((m-72)/12)),np.arange(len(S['kal'])),S['kal']) for m in range(55,80)}
    C=[[60,67,72,76],[59,67,71,74],[57,64,69,72],[57,65,69,72]];b=60/84/2;j=0
    while j*b<tot-2.5: add(mu,P[C[(j//8)%4][[0,2,1,3,2,1,3,2][j%8]]],j*b,.022 if j%8 else .03);j+=1
    y=x+fx+mu;pk=abs(y).max();wv=wave.open(str(out),'wb');wv.setnchannels(1);wv.setsampwidth(2);wv.setframerate(SR);wv.writeframes((np.clip(y*min(1,.9/pk),-1,1)*32767).astype('<i2').tobytes());wv.close()
def ts(t): return f'{int(t//3600):02}:{int(t//60%60):02}:{int(t%60):02},{int(t%1*1000):03}'
if __name__=='__main__':
    T,A,tot=timeline();nf={k:len(list((W/k).glob('*.jpg'))) for k in['s1','s2','s3','s4','s5','s6','s7']};url=html();print(v,round(tot,1),[(s['id'],round(s['start'],1)) for s in T])
    if len(sys.argv)>3:
        o=W.parent/'shots';shutil.rmtree(o,ignore_errors=True);o.mkdir();rend((url,T,nf,[s['start']+s['dur']-.15 for s in T],str(o),True));sys.exit()
    F=round(tot*FPS);K=3;P=[str(W.parent/f'{v}_{i}.mp4') for i in range(K)]
    with ProcessPoolExecutor(K) as ex: list(ex.map(rend,[(url,T,nf,range(F*i//K,F*(i+1)//K),P[i],False) for i in range(K)]))
    mix(T,A,tot,W.parent/f'{v}.wav');(W.parent/f'{v}.txt').write_text(''.join(f"file '{pathlib.Path(p).as_posix()}'\n" for p in P))
    out=H.parent/f'Cek Hasil MCU - {v}.mp4'
    sp.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(W.parent/f'{v}.txt'),'-i',str(W.parent/f'{v}.wav'),'-c:v','copy','-af','loudnorm=I=-16:TP=-1.5:LRA=11','-ar','48000','-c:a','aac','-b:a','160k','-movflags','+faststart','-shortest',str(out)],check=True)
    n=0;L=[]
    for s in T:
        q=re.split(r'(?<=[.!?])\s+',s['text']);c=s['start']+.25;z=sum(map(len,q))
        for r in q: d=s['voice']*len(r)/z;n+=1;L.append(f"{n}\n{ts(c)} --> {ts(c+d)}\n{r}\n");c+=d
    out.with_suffix('.srt').write_text('\n'.join(L),encoding='utf-8')
