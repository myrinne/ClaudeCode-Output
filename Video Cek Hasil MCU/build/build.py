# python build.py <gadis|ava> <folder kerja> [shots]   -> ../Cek Hasil MCU - <voice>.mp4 + .srt
import sys,json,subprocess as sp,pathlib,wave,numpy as np,shutil,re,os
from concurrent.futures import ProcessPoolExecutor
v,W=sys.argv[1],pathlib.Path(sys.argv[2]);SR=48000;H=pathlib.Path(__file__).parent.resolve();FPS=30
def ld(f):
    b=sp.run(['ffmpeg','-v','error','-i',str(f),'-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout;return np.frombuffer(b,np.float32).copy()
CUE=dict(hook={.55:'dibaca'},why={.22:'belum',.52:'Kalau'},intro={.55:'Langkahnya'},s6={.7:'lalu'},read={.5:'Kesimpulan',.64:'Saran',.78:'lalu'},act={.3:'Jangan',.64:'Bawa',.78:'poli'},out={.13:'buka',.29:'baca',.44:'lalu',.82:'Terima'})
TITIK,KOMA=.45,.18  # jeda alami (detik); jeda bawaan suara ~0,95 dan ~0,45
def rapat(a,words):
    """Pendekkan jeda bawaan suara; kembalikan audio dan waktu kata yang baru."""
    e=np.sqrt(np.convolve(a**2,np.ones(480)/480,'same'));q=e<.006;d=np.flatnonzero(np.diff(np.r_[0,q.astype(int),0]));cut=[]
    for i,j in zip(d[::2],d[1::2]):
        L=(j-i)/SR
        if i<SR*.05: cut.append((0,max(0,j-int(.09*SR))))
        elif j>len(a)-SR*.05: cut.append((min(len(a),i+int(.12*SR)),len(a)))
        elif L>.25:
            k=int((TITIK if L>.7 else KOMA)*SR);cut.append((i+int(k*.6),j-(k-int(k*.6))))
    o=[];p=0
    for i,j in cut: o.append(a[p:i]);p=j
    o.append(a[p:]);n=int(.006*SR);r=np.linspace(0,1,n);o=[x.copy() for x in o if len(x)>2*n]
    for x in o: x[:n]*=r;x[-n:]*=r[::-1]
    return np.concatenate(o),[(max(0,t-sum(max(0,min(j,t*SR)-i) for i,j in cut)/SR),w) for t,_,w in words]
def klip(k): return ld(H/f'audio/{v}/{k}.mp3'),json.load(open(H/f'audio/{v}/{k}.json',encoding='utf-8'))
def keenam(a,w,tambah=.09):
    """'Keenam' dengan e lemah: vokal lemah pada 'Kenam' (0,262-0,300 dtk klip s6) dipanjangkan mulus (TD-PSOLA, nada tetap meluncur turun)."""
    assert w[0][2]=='Kenam' and abs(w[1][0]-1.0028)<.01,'klip s6 berubah: ukur ulang letak vokal'
    p,q=int(.258*SR),int(.302*SR);m=[p+int(np.argmax(a[p:p+220]))]
    while m[-1]<q:  # tanda tiap periode nada
        c=m[-1];x=a[c-110:c+110];m.append(c+max(range(190,260),key=lambda l:float(np.dot(x,a[c+l-110:c+l+110])/np.linalg.norm(a[c+l-110:c+l+110]))))
    L=m[-1]-m[0];D=int(tambah*SR);k=(L+D)/L;out=np.zeros(L+D+600);bobot=np.zeros(L+D+600);t=0.
    while t<=L+D:
        i=min(range(len(m)-1),key=lambda i:abs(m[i]-m[0]-t/k));P=m[i+1]-m[i];g=np.hanning(2*P+1);o=int(round(t))+300-P
        out[o:o+2*P+1]+=a[m[i]-P:m[i]+P+1]*g;bobot[o:o+2*P+1]+=g;t+=P
    v_=(out/np.maximum(bobot,.3))[300:300+L+D];n=200;r=np.linspace(0,1,n);y=a.copy();kiri=y[:m[0]+n].copy();kiri[-n:]=kiri[-n:]*(1-r)+v_[:n]*r
    kanan=y[m[-1]-n:].copy();kanan[:n]=kanan[:n]*r+v_[-n:]*(1-r)
    return np.concatenate([kiri,v_[n:-n],kanan]).astype(np.float32),[w[0]]+[[z[0]+tambah,*z[1:]] for z in w[1:]]
def ucap(k,u):
    if isinstance(u,str): return rapat(*(keenam(*klip(k)) if k=='s6' else klip(k)))
    A=[];W=[];t=0
    for i,x in enumerate(u):  # sambung potongan; potongan bernada naik sedikit lebih keras
        a,w=klip(f'{k}_{i}')
        if x[3]: c=next(y for y in w if y[2]==x[3])[0];a=a[:int((c-.03)*SR)];w=[y for y in w if y[0]<c]
        a,w=rapat(a,w);z=np.flatnonzero(abs(a)>.01);a=a[:z[-1]+int(.04*SR)];a=a*(.12*(1.2 if i==1 else 1)/np.sqrt((a[abs(a)>.02]**2).mean()))
        g=np.zeros(int((0 if i==len(u)-1 else .07 if x[3] else .34)*SR));A+=[a,g];W+=[(y+t,q) for y,q in w];t+=(len(a)+len(g))/SR
    return np.concatenate(A).astype(np.float32),W
def timeline():
    N=json.load(open(H/'naskah.json',encoding='utf-8'));T=[];A=[];t=0
    for k,x,*u in N:
        u=u[0] if u else x;a,w=ucap(k,u);lisan=u if isinstance(u,str) else ' '.join(([y[0][:y[0].index(y[3])] if y[3] else y[0]][0]).strip() for y in u)
        d=len(a)/SR;tot=round((d+.25+(1.6 if k=='out' else .8 if k=='act' else .4 if k[1:].isdigit() else .2))*FPS)/FPS
        if k[1:].isdigit(): tot=max(tot,3.3)
        T.append(dict(id=k,start=t,dur=tot,voice=float(d),text=x,lisan=lisan,w=[(float(y)+.25,q) for y,q in w],cue={str(c):float(next(y for y,z in w if z==q))+.2 for c,q in CUE.get(k,{}).items()}));A.append(a);t+=tot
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
        add(x,a/np.sqrt((a[abs(a)>.02]**2).mean())*.12,s['start']+.25,1);k=s['id'];f=lambda q:s['start']+s['cue'][str(q)]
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
    out=H.parent/f'Cek Hasil MCU - {v}.mp4'
    if os.environ.get('HANYA_SRT')!='1':
        F=round(tot*FPS);K=3;P=[str(W.parent/f'{v}_{i}.mp4') for i in range(K)]
        with ProcessPoolExecutor(K) as ex: list(ex.map(rend,[(url,T,nf,range(F*i//K,F*(i+1)//K),P[i],False) for i in range(K)]))
        mix(T,A,tot,W.parent/f'{v}.wav');(W.parent/f'{v}.txt').write_text(''.join(f"file '{pathlib.Path(p).as_posix()}'\n" for p in P))
        sp.run(['ffmpeg','-v','error','-y','-f','concat','-safe','0','-i',str(W.parent/f'{v}.txt'),'-i',str(W.parent/f'{v}.wav'),'-c:v','copy','-af','loudnorm=I=-16:TP=-1.5:LRA=11','-ar','48000','-c:a','aac','-b:a','160k','-movflags','+faststart','-shortest',str(out)],check=True)
    n=0;L=[]
    for s in T:
        q=re.split(r'(?<=[.!?])\s+',s['text']);u=re.split(r'(?<=[.!?])\s+',s['lisan']);i=0;st=[];assert len(u)==len(q),(u,q)
        for r in u:  # awal kalimat = kemunculan kata pertamanya
            c=re.sub(r'\W+$','',r.split()[0]);i=next(z for z in range(i,len(s['w'])) if s['w'][z][1]==c);st.append(s['start']+s['w'][i][0]);i+=1
        for j,r in enumerate(q): n+=1;L.append(f"{n}\n{ts(st[j])} --> {ts(st[j+1]-.05 if j+1<len(q) else s['start']+.25+s['voice'])}\n{r}\n")
    out.with_suffix('.srt').write_text('\n'.join(L),encoding='utf-8')
