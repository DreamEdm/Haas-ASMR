import json, re, unicodedata, math, os
from pathlib import Path
import numpy as np
import soundfile as sf
from scipy import signal
from scipy.fft import rfft,irfft,dct
from scipy.optimize import minimize
from scipy.special import expit
from rapidfuzz.distance import Levenshtein
def norm(text):
    text=unicodedata.normalize("NFKC",text)
    s=''.join(chr(ord(c)-96) if 'ァ'<=c<='ヶ' else c for c in text)
    return re.sub('[^ぁ-ん一-鿿々0-9]','',s).translate(str.maketrans('ぁぃぅぇぉ','あいうえお'))

def base_sound(s):
    phones=s.replace('っ','')
    if not phones:return None
    if set(phones)=={'ん'}:return 'ん'
    simple=phones.lstrip('ん').rstrip('ん')
    for vowel,group in zip('あいうえお',['あは','いひ','うふ','えへ','おほ']):
        if simple and set(simple).issubset(group):return vowel
    return None

def proposals(src,track,tokens):
    groups=[]
    for tm,word in tokens:
        s=norm(word)
        if not s:continue
        if not groups or tm-groups[-1][1]>.32:
            groups.append([tm,tm,s])
        else:
            groups[-1][1]=tm
            groups[-1][2]+=s
    hyp=''.join(g[2] for g in groups)
    mapping={}
    for op,i,j,p,q in Levenshtein.opcodes(hyp,src):
        if op=='equal':mapping.update(zip(range(i,j),range(p,q)))
    offset=0
    for k,(ts,te,word) in enumerate(groups):
        i=offset
        offset+=len(word)
        label=base_sound(word)
        if label is None or len(word)>7:continue
        # A match for one vowel by itself is insufficient. Require matching
        # context on both sides and separate script support from ASR labels.
        near=[p for p in range(i,offset) if p in mapping and hyp[p] in 'あいうえおんほはふひへ']
        before=sum(p in mapping for p in range(i-24,i))
        after=sum(p in mapping for p in range(offset,offset+24))
        support=bool(near and min(before,after)>=8)
        prev=groups[k-1][1] if k else 0
        nxt=groups[k+1][0] if k+1<len(groups) else te+2
        left=max(0,ts-.52,(prev+ts)*.5-.14)
        right=min(te+.48,(nxt+te)*.5-.07)
        yield dict(track=track,time=ts,tail=te,label=label,support=support,
                   lo=round(left,4),hi=round(right,4),word=word)

def read_pair(wav,lo,hi):
    wav.seek(min(len(wav),max(0,round(lo*wav.samplerate))))
    z=wav.read(round((hi-lo)*wav.samplerate),dtype='float32')
    return signal.resample_poly(z,12000,wav.samplerate,axis=0)
fs=12000
freq=np.fft.rfftfreq(1024,1/fs)
edges=700*(10**(np.linspace(np.log10(1+120/700),np.log10(1+5200/700),42))-1)
mel=np.maximum(0,np.minimum((freq[None,:]-edges[:-2,None])/np.diff(edges)[:-1,None],(edges[2:,None]-freq[None,:])/np.diff(edges)[1:,None]))
win=np.hanning(480)
factor=irfft(abs(rfft(win,n=1024))**2)[:111]
hp=signal.butter(4,110,fs=fs,btype='highpass',output='sos')

def features(wav,lo,hi,center):
    z=read_pair(wav,lo,hi)
    if len(z)<840:return None
    x=signal.sosfiltfilt(hp,z,axis=0)
    frames=np.lib.stride_tricks.sliding_window_view(x,480,axis=0)[::120]
    en=10*np.log10(1.e-12+(frames**2).mean(axis=-1))
    spectra=abs(rfft(frames*win,n=1024,axis=-1))**2
    corr=irfft(spectra,axis=-1)[:,:,:111]
    corr=corr/(corr[:,:,:1]+1e-14)*factor[0]/factor
    peaks=(corr>np.roll(corr,1,axis=-1))&(corr>=np.roll(corr,-1,axis=-1))
    peaks[:,:,:15]=False
    peaks[:,:,-1]=False
    idx=np.where(peaks,corr-.05*np.log2(1+np.arange(111)/14),0).argmax(axis=-1)
    strength=np.take_along_axis(corr,idx[:,:,None],axis=-1)[:,:,0]*(idx>0)
    candidate=(strength>.55)&(en>-54)
    selected=np.flatnonzero(candidate.any(axis=1))
    if len(selected)<6:return None
    runs=np.split(selected,np.where(np.diff(selected)>9)[0]+1)
    def score(g):
        delta=abs(lo+np.median(g)*.01+.02-center)
        return len(g)**.65*np.exp(-delta/.18)*strength[g].mean()
    g=max(runs,key=score)
    if len(g)<6:return None
    if abs(lo+np.median(g)*.01+.02-center)>.33 and hi-lo<1.6:return None
    db=10*np.log10(1e-12+spectra[g]@mel.T)
    db-=db.mean(axis=2,keepdims=True)
    coef=dct(db,axis=-1,norm='ortho')[:,:,1:14]
    def resize(seq):
        return np.array([np.stack([np.interp(np.linspace(0,len(m)-1,12),np.arange(len(m)),r) for r in m.T],axis=1) for m in seq.transpose(1,0,2)])
    hints=dict(start=round(lo+g[0]*.01+.02,3),end=round(lo+g[-1]*.01+.03,3),
               f0=int(np.median(fs/idx[g][candidate[g]])),frames=len(g),periodicity=round(float(strength[g].mean()),3),
               stereo_db=round(float(np.median(en[g,0]-en[g,1])),2))
    return hints,resize(db),resize(coef)

def describe(wav,item):
    start,end=item['start'],item['end']
    frame=600
    samples=read_pair(wav,start-.025,end+.025)
    pair=signal.sosfiltfilt(hp,samples,axis=0)
    frames=np.lib.stride_tricks.sliding_window_view(pair,frame,axis=0)[::120]
    power=abs(np.fft.rfft(frames*np.hanning(frame),n=2048,axis=-1))**2
    power=power.mean(axis=1)
    freq=np.fft.rfftfreq(2048,1/12000)
    ac=np.fft.irfft(power,axis=1)[:,:111]
    window=np.hanning(frame)
    winac=np.correlate(window,window,'full')[frame-1:frame+110]
    ac=ac*winac[0]/winac/(ac[:,0:1]+1e-9)
    peaks=(ac>np.roll(ac,-1,axis=1))&(ac>=np.roll(ac,1,axis=1))
    peaks[:,:15]=False
    peaks[:,-1]=False
    lags=np.argmax(np.where(peaks,ac-.05*np.log2(1+np.arange(111)/14),0),axis=1)
    strength=ac[np.arange(len(ac)),lags]*(lags>0)
    good=(strength>.52)&(power.sum(axis=1)>power.sum(axis=1).max()*.002)
    if good.sum()<3:
        good=np.argsort(strength)[-3:]
    power=power[good]
    f0=12000/np.maximum(lags[good],1)
    power=power/(power.sum(axis=1,keepdims=True)+1e-20)
    def band(lo,hi):
        return 10*np.log10(1e-9+power[:,(freq>=lo)&(freq<hi)].sum(axis=1))
    def harmonic(k):
        centers=np.rint(k*f0/freq[1]).astype(int)
        ix=np.clip(centers[:,None]+np.arange(-6,7),0,len(freq)-1)
        return 10*np.log10(1e-9+np.take_along_axis(power,ix,axis=1).sum(axis=1))
    h1,h2,h3,h4=[harmonic(k) for k in (1,2,3,4)]
    bands=[band(l,r) for l,r in [(120,390),(390,650),(650,1050),(1050,1600),(1600,2400),(2400,3400),(3400,5000)]]
    contrasts=[band(120,400)-band(450,1100),band(120,500)-band(500,2500),
               band(200,500)-band(1200,2000),band(500,900)-band(1000,1500),
               band(2500,4000)-band(500,1500)]
    shape=[h1,h1-h2,h1-h3,h1-h4,h2-h3,np.log10(power@freq+1),
           np.log10(1+freq[np.argmax(power,axis=1)])]
    features=np.stack(bands+contrasts+shape,axis=1)
    return np.r_[np.median(features,axis=0),np.percentile(features,75,axis=0)-np.percentile(features,25,axis=0)]

def distances(x,y):
    # Shape [examples, channels, time, feature]. Duration-normalized DTW.
    # Per-frame cosine normalization alleviates level differences.
    def unit(a):
        return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-8)
    a,b=unit(x),unit(y)
    n,m,L=len(a),len(b),a.shape[2]
    result=np.empty((2,n,m))
    for ch in range(2):
        steps=np.full((L+1,L+1,n,m),np.inf,dtype=np.float32)
        steps[0,0]=0
        for i in range(1,L+1):
            for j in range(max(1,i-3),min(L+1,i+4)):
                d=1-a[:,ch,i-1]@b[:,ch,j-1].T
                steps[i,j]=np.minimum(steps[i-1,j-1],np.minimum(steps[i-1,j],steps[i,j-1])+.015)+d
        result[ch]=steps[-1,-1]/L
    return result

def pair_dist(query,ref):
    mf=distances(query['mfcc'],ref['mfcc'])
    mel=distances(query['mel'],ref['mel'])
    return np.stack((mel[0],mel[1],mf[0],mf[1]))

def predict(d,idx,bank):
    # Restrict each class to its best example per track. Average the nearest
    # three distinct tracks to reduce the influence of repeated clips.
    labels=sorted(set(r['label'] for r in bank))
    tags=np.array([v['label'] for v in bank])
    tr=np.array([v['track'] for v in bank])
    d=d.copy()
    d[:,np.array(idx)[:,None]==tr[None,:]]=np.inf
    scores=[]
    for label in labels:
        match=tr[tags==label]
        vals=np.stack([d[:,:,(tr==s)&(tags==label)].min(axis=2) for s in np.unique(match)],axis=-1)
        vals=np.sort(vals,axis=2)[:,:,:3]
        available=np.isfinite(vals)
        scores.append(np.where(available,vals,0).sum(axis=2)/np.maximum(1,available.sum(axis=2)))
        scores[-1][~available.any(axis=2)]=np.inf
    scores=np.stack(scores,axis=2)
    methods={}
    for name,ids in [('Mel',[0,1]),('MFCC',[2,3]),('Both',[0,1,2,3]),('L',[0,2]),('R',[1,3])]:
        ds=d[ids].mean(axis=0)
        costs=scores[ids].mean(axis=0)
        top=costs.argsort(axis=1)
        margins=1-np.sort(costs,axis=1)[:,0]/np.maximum(1e-10,np.sort(costs,axis=1)[:,1])
        methods[name]=[dict(label=labels[a[0]],runner=labels[a[1]],margin=float(margin),nearest=tags[j],
                            sample=int(j),score=float(cost[a[0]])) for a,j,margin,cost in zip(top,np.argmin(ds,axis=1),margins,costs)]
    return methods

def measure(wav,a,b):
    # Longest coherent voiced run in this cue. Ignore extra display padding.
    fs=wav.samplerate
    wav.seek(round(a*fs))
    z=wav.read(round((b-a)*fs),dtype='float32',always_2d=True)
    if len(z)<.06*fs:return {}
    z=signal.resample_poly(z,12000,fs,axis=0)
    z=signal.sosfiltfilt(signal.butter(4,110,fs=12000,btype='highpass',output='sos'),z,axis=0)
    fr=np.lib.stride_tricks.sliding_window_view(z,480,axis=0)[::120]
    db=10*np.log10(1e-12+np.mean(fr**2,axis=-1))
    win=np.hanning(480)
    power=abs(np.fft.rfft(fr*win,n=1024,axis=-1))**2
    ac=np.fft.irfft(power,axis=-1)[...,:111]
    wc=np.fft.irfft(abs(np.fft.rfft(win,n=1024))**2)[:111]
    ac=ac/(ac[...,:1]+1e-12)*wc[0]/wc
    peaks=(ac>np.roll(ac,1,-1)) & (ac>=np.roll(ac,-1,-1))
    peaks[...,:16]=False
    peaks[...,-1]=False
    lag=np.argmax(np.where(peaks,ac-.05*np.log2(1+np.arange(111)/14),0),axis=-1)
    per=np.take_along_axis(ac,lag[...,None],axis=-1)[...,0]
    voiced=(lag>0)&(per>.65)&(db>-50)
    ii=np.flatnonzero(voiced.any(axis=1))
    if len(ii)<6:return {}
    g=max(np.split(ii,np.where(np.diff(ii)>10)[0]+1),key=len)
    if len(g)<6:return {}
    pitch=12000/lag[g][voiced[g]]
    return dict(dur=round((g[-1]-g[0]+1)*.01,3),level=round(float(np.median(db[g].max(axis=1))),1),
                fill=round(len(g)/(g[-1]-g[0]+1),3),pitch=round(float(np.median(pitch)),1))

def token(txt):
    # Only self-contained sounds, never dialogue, never a multi-event suffix.
    m=re.fullmatch(r'…*([あぁはぃいひうぅふぇえへぉおほんっ゛]+)([〜～…♡♥、]*)',txt)
    if not m:return
    base=m[1].translate(str.maketrans('ぁはぃひぅふぇへぉほ','ああいいううええおお')).replace('゛','').replace('っ','')
    if not base:return
    base=base.lstrip('ん') or 'ん'
    if len(set(base))!=1:return
    return base[0],m[2].replace('～','〜').replace('♥','♡').replace('、','')

def infer(q,refs):
    # Match by local time and sound, with a separate vote from acoustic peers.
    def distance(r):
        return abs(q['t']-r['t'])
    def cost(r):
        if 'pitch' not in r or 'pitch' not in q:return 6.
        return (abs(math.log2(q['dur']/r['dur']))+abs(math.log2(q['pitch']/r['pitch']))*2+
                abs(q['level']-r['level'])/10+abs(q['fill']-r['fill'])+(r['phone']!=q['phone']))
    local=sorted((r for r in refs if distance(r)<=30),key=distance)[:6]
    near=sorted((r for r in refs if cost(r)<6),key=cost)[:7]
    def weights(pool,weight):
        w=[weight(r) for r in pool]
        return [(r,v/sum(w)) for r,v in zip(pool,w)]
    loc=weights(local,lambda r:math.exp(-distance(r)/6)*(1.4 if r['phone']==q['phone'] else 1))
    ac=weights(near,lambda r:math.exp(-cost(r)))
    if not loc and not ac:
        return '',{'local':'','similar':'','status':'无参照'}
    mix=.65 if loc and ac else float(bool(loc))
    def vote(fn):
        return mix*sum(v*fn(r['style']) for r,v in loc)+(1-mix)*sum(v*fn(r['style']) for r,v in ac)
    h=vote(lambda s:'♡' in s)
    dot=vote(lambda s:'…' in s)
    pair=vote(lambda s:'♡♡' in s)
    wave=vote(lambda s:'〜' in s)
    ds=[r['dur'] for r in refs if 'dur' in r]
    long=bool(len(ds)>=10 and q.get('dur',0)>=max(.4,np.quantile(ds,.75)) and q.get('fill',0)>=.65)
    # Reserve prolongation for a sustained sound in a work that uses waves.
    extend=long and (wave>.05 or sum('〜' in r['style'] for r in refs)>=3 and h>=.35)
    hearts='♡'*(1+int(pair>=.35 and h>=.65)) if h>=.5 or (extend and h>=.35) else ''
    dots='…' if dot>=.5 else ''
    tail=hearts+dots if vote(lambda s:'♡…' in s)>vote(lambda s:'…♡' in s) else dots+hearts
    style=('〜' if extend else '')+tail
    # Prefer a complete nearby pattern over independent decisions on every mark.
    # A long, continuous sound must also have support for stretching in the bank.
    blend=style
    closest=local[0] if local else None
    stretch=extend and any('〜' in r['style'] for r in near[:3])
    if closest and distance(closest)<=8:
        st=closest['style']
        if stretch:
            style='〜'+tail
        elif '〜' not in st:
            style=st
        else:
            style=tail
    elif not stretch:
        style=tail
    return style,dict(blend=blend,local=' '.join(r['num'] for r,v in loc[:3]),similar=' '.join(r['num'] for r,v in ac[:3]),
                      heart=round(h,3),ellipsis=round(dot,3),double=round(pair,3),wave=round(wave,3),long=int(long))


def build(job):
    values=[]
    tokens=[(r['t']/1000,r['s']) for r in job['events']]
    src=norm(Path(job['script']).read_text('utf-8-sig'))
    with sf.SoundFile(job['wav']) as wav:
        for row in proposals(src,job['key'],tokens):
            if not row['support']:continue
            feat=features(wav,row['lo'],row['hi'],(row['time']+row['tail'])/2-.14)
            if feat:
                hints,m,c=feat
                values.append((row['label'],m,c,describe(wav,hints)))
    if not values and (Path(job['bank'])/(job['key']+'.npz')).exists():
        raise ValueError('No references extracted. Use a fresh reference directory')
    if values:
        labels,m,c,x=zip(*values)
        path=Path(job['bank'])/(job['key']+'.npz')
        tmp=path.with_suffix('.tmp')
        with tmp.open('xb') as f:np.savez_compressed(f,labels=labels,mel=m,mfcc=c,raw=x)
        os.replace(tmp,path)
    print('reference sounds='+str(len(values)))

def nasal(X,y,T):
    # Balanced regularized logistic with unpenalized intercept, C=0.1.
    mean=X.mean(axis=0);sd=X.std(axis=0);sd[sd<1e-10]=1
    a=(X-mean)/sd
    w=np.where(y,len(y)/(2*y.sum()),len(y)/(2*(len(y)-y.sum())))
    def loss(v):
        z=a@v[:-1]+v[-1]
        g=w*(expit(z)-y)
        return (w@(np.logaddexp(0,z)-y*z)+5*v[:-1]@v[:-1],np.r_[a.T@g+10*v[:-1],g.sum()])
    fit=minimize(loss,np.zeros(X.shape[1]+1),method='L-BFGS-B',jac=True)
    if not fit.success:raise ValueError('nasal fit failed')
    return expit((T-mean)/sd@fit.x[:-1]+fit.x[-1])

def augment(wav,job,items,info):
    if job.get('offset'):raise ValueError('full mode requires zero media offset')
    bank=[];X={k:[] for k in ['mel','mfcc','raw']}
    for p in sorted(Path(job['bank']).glob('*.npz')):
        if p.stem==job['key']:continue
        with np.load(p,allow_pickle=False) as data:
            bank.extend(dict(track=p.stem,label=str(label)) for label in data['labels'])
            for key in X:X[key].extend(data[key])
    if len(set(r['label'] for r in bank))<2 or len(bank)<8:
        raise ValueError('Build more references first with --build-bank')
    X={k:np.array(v) for k,v in X.items()}
    refs=[]
    for i,c in enumerate(items):
        u=token(c['s'])
        if u:
            a,b=c['a']/1000,c['b']/1000
            refs.append(dict(num=str(i+1),phone=u[0],style=u[1],t=(a+b)/2,**measure(wav,a,b)))
    additions=[];test=[]
    for gap in info['gaps']:
        if not gap['vocal'] or not gap['selected']:continue
        for event in gap['candidates']:
            if event['a'] in gap['selected']:continue
            a,b=event['a'],event['b']
            l=max([x['b'] for x in items if x['b']<=a]+[gap['a']])
            r=min([x['a'] for x in items if x['a']>=b]+[gap['b']])
            if r-l<350 or any(x['a']<b and x['b']>a for x in items):continue
            feat=features(wav,max(0,a/1000-.05),b/1000+.05,(a+b)/2000)
            if feat:
                attr,m,c=feat
                test.append((a,b,l,r,m,c,describe(wav,attr)))
    if not test:return items
    y=np.array([v['label']=='ん' for v in bank])
    for start in range(0,len(test),32):
        batch=test[start:start+32]
        T={k:np.stack([p[j] for p in batch]) for j,k in enumerate(X,4)}
        preds=predict(pair_dist(T,X),[job['key']]*len(batch),bank)['Both']
        if y.any() and not y.all():
            med=lambda d:np.median(d['mel'].mean(axis=1),axis=1)
            score=(nasal(X['raw'],y,T['raw'])+nasal(med(X),y,med(T)))/2
        for idx,((a,b,l,r,*_),p) in enumerate(zip(batch,preds)):
            pair=[p['label'],p['runner']]
            phone=pair[0]
            if 'ん' in pair and p['margin']<.1 and not y.all():
                phone='ん' if score[idx]>=.50 else next(x for x in pair if x!='ん')
            q=dict(phone=phone,t=(a+b)/2000,**measure(wav,a/1000,b/1000))
            q['dur']=(b-a)/1000
            style,_=infer(q,refs)
            additions.append(dict(a=max(l,a-80),b=min(r,b+140),s=phone+style,lock=True))
    info['extra']=len(additions)
    return sorted(items+additions,key=lambda r:r['a'])
