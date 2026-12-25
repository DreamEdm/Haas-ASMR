"""Script-only reconstruction. All offsets index the original Unicode text."""
from pathlib import Path
from rapidfuzz.distance import Levenshtein
from collections import defaultdict
import re, unicodedata, json, sys, html
import hashlib, os
import numpy as np
import soundfile as sf
from scipy import signal
from scipy.ndimage import uniform_filter1d

def norm(s):
    s=unicodedata.normalize('NFKC',s)
    return ''.join(chr(ord(c)-96) if 'ァ'<=c<='ヶ' else c for c in s
                   if c.isalnum() and c!='ー').lower()

def body(path,rows=None):
    raw=Path(path).read_text('utf-8-sig').splitlines()
    if any('\0' in s for s in raw):raise ValueError('Invalid UTF-8 script')
    # Track headings sometimes have a separate title before the first blank.
    head=0
    if raw and re.fullmatch(r'[【\[]\s*(?:トラック|track|第)\s*\d+[^】\]]*[】\]]',raw[0].strip(),re.I):
        head=1
        if len(raw)>2 and len(raw[1])>=35 and not raw[2].strip():
            from rapidfuzz.fuzz import partial_ratio
            first=norm(''.join(c['s'] for c in (rows or [])[:8]))
            title=norm(raw[1])
            if not first or partial_ratio(title,first)<55:head=2
    text=''; audit=[]
    for i,line in enumerate(raw,1):
        chunks=[]
        meta=i<=head or re.fullmatch(r'\s*(?:【[^】]*】|※.*|#\s+.*|[（(](?:SE|BGM|演技|演出|指示|ト書き|効果音)[：:].*[）)])\s*',line,re.I)
        for m in re.finditer(r'(?<=[一-鿿])\([ぁ-ん]+\)|\s+|.',line):
            part=m[0]
            k='metadata' if meta else 'space' if part.isspace() else 'reading' if len(part)>1 and part.startswith('(') else 'body'
            if chunks and chunks[-1][0]==k: chunks[-1][1]+=part
            else:chunks.append([k,part])
        assert ''.join(c[1] for c in chunks)==line
        s=''.join(t for k,t in chunks if k=='body')
        audit.append([len(text),len(text)+len(s),chunks])
        text+=s
    return text,audit

def split_atoms(s):
    # Retain complete suffixes, opening brackets go with the following sound.
    return [(m.start(),m.end()) for m in re.finditer(r'[「『（(]*[^♡♥。…、!?！？💢〜～」』）)「『（(]+[♡♥。…、!?！？💢〜～」』）)]*|.',s)]

def sound(s):
    t=norm(s)
    return bool(t and re.fullmatch('[あぁいぃうぅえぇおぉんっはひふへほ]+',t))

def align(s,rows,audit):
    sa=[(i,x) for i,c in enumerate(s) for x in norm(c)]
    hb=[(i,x) for i,c in enumerate(rows) for x in norm(c['s'])]
    a=''.join(x for i,x in sa);b=''.join(x for i,x in hb)
    if not a or not b:raise ValueError('Empty script or ASR')
    hits=defaultdict(list)
    # Lock monotone exact phrases before aligning noisy interstitial kana.
    from difflib import SequenceMatcher
    def ops():
        x=y=0
        matcher=SequenceMatcher(None,a,b,autojunk=False)
        for i,j,n in matcher.get_matching_blocks():
            if n and (n<4 or len(set(a[i:i+n]))<3):continue
            for op,l,r,u,v in Levenshtein.opcodes(a[x:i],b[y:j]):
                yield op,x+l,x+r,y+u,y+v
            if n:yield 'equal',i,i+n,j,j+n
            x=i+n;y=j+n
    for op,l,r,u,v in ops():
        if op=='equal':
            for j,k in zip(range(l,r),range(u,v)):hits[hb[k][0]].append((sa[j][0],j,k))
    matched=sum(map(len,hits.values()))
    ratio=matched/len(b)
    if ratio<.45 or matched/len(a)<.16 or matched<min(6,max(len(a),len(b))):
        raise ValueError('Script does not match audio / wrong track (%.1f%% ASR coverage)'%(100*ratio))
    # A distant isolated kana should not annex an entire intervening passage.
    valid=[]
    prefix=[0]
    for row in rows:prefix.append(prefix[-1]+len(norm(row['s'])))
    for i,h in sorted(hits.items()):
        m=len(norm(rows[i]['s']))
        if len(h)<2 and m>3:continue
        if m<=3 and len(h)>1 and h[-1][1]-h[0][1]>=m+1:
            h=h[:1] if h[0][2]==prefix[i] else h[-1:]
        if m>2 and len(h)==1 and s[h[0][0]] in 'っッ':continue
        while len(h)>2 and h[1][1]-h[0][1]>h[1][2]-h[0][2]+3:h=h[1:]
        while len(h)>2 and h[-1][1]-h[-2][1]>h[-1][2]-h[-2][2]+3:h=h[:-1]
        valid.append((i,h))
    if not valid:raise ValueError('No stable anchors')
    # In long runs of repeated script sounds, isolated ASR vowels are
    # unreliable anchors. Allocate the entire run once between dialogue cues.
    keep=[]
    for k,(i,h) in enumerate(valid):
        if k and k+1<len(valid) and sound(rows[i]['s']):
            j=k
            while j+1<len(valid) and sound(rows[valid[j][0]]['s']):j+=1
            left=keep[-1] if keep else None
            right=valid[j]
            if left and j>k and rows[right[0]]['a']-rows[left[0]]['b']>12000:
                between=s[left[1][-1][0]+1:right[1][0][0]]
                if len(groups(between))>=4:continue
        keep.append((i,h))
    valid=keep
    boundaries={0,len(s)}
    for left,right,_ in audit:
        for u,v in split_atoms(s[left:right]):boundaries.update((left+u,left+v))
    starts={};ends={};gaps={}
    for k,(i,h) in enumerate(valid):
        prev=valid[k-1] if k else None
        lo=prev[1][-1][0]+1 if prev else 0
        hi=h[0][0]
        # Estimate unrecognized characters at either margin using the ASR text.
        lead=h[0][2]-prefix[i]
        tail=0
        if prev:
            tail=prefix[prev[0]+1]-prev[1][-1][2]-1
        possible=[p for p in range(lo,hi+1) if p in boundaries]
        start=rows[i]['a']
        end=rows[prev[0]]['b'] if prev else 0
        if possible:
            left=min(possible,key=lambda p:abs(len(norm(s[lo:p]))-tail))
            right=min(reversed(possible),key=lambda p:abs(len(norm(s[p:hi]))-lead))
            if not prev:left=0
            if prev and left<right and norm(s[left:right]).strip('っ')=='':
                left=right
            if prev and left<right:
                while left<right and s[left] in 'っッ♡♥💢…〜～。！？、』）':left+=1
            # Leading ellipses on the next line stay with the next dialogue.
            if right>left:
                right=max([p for p,q,_ in audit if left<p<right and not norm(s[p:right]) and q>right] or [right])
            if right<left or start-end<320 or not norm(s[left:right]):
                left=right=min(possible,key=lambda p:abs(len(norm(s[lo:p]))-tail)+abs(len(norm(s[p:hi]))-lead))
                if not prev:left=right=0
        else:
            left=right=max(lo,min(hi,lo+tail)) if prev else 0
        if prev:ends[prev[0]]=left
        starts[i]=right
        if right>left:gaps[i]=(left,right,end,start)
    i,h=valid[-1]
    at=next((p for p in sorted(boundaries) if p>h[-1][0]),len(s))
    ends[i]=len(s)
    return starts,ends,gaps,ratio,at

def groups(s):
    atoms=[s[a:b] for a,b in split_atoms(s)]
    result=[]
    for t in atoms:
        if result and (not norm(t) or not norm(result[-1])):result[-1]+=t
        else:result.append(t)
    return result

def segments(wav,a,b,offset):
    # Streaming 10 ms hops, RMS of stronger channel; require sustained periodicity.
    fs=wav.samplerate
    lo=max(0,round((a-offset)*fs/1000))
    hi=min(len(wav),round((b-offset)*fs/1000))
    if hi-lo<fs*.08:return np.array([]),np.array([]),a
    wav.seek(lo)
    lv=[];vo=[];pending=np.empty((0,wav.channels))
    while wav.tell()<hi:
        z=wav.read(min(4*fs,hi-wav.tell()),dtype='float32',always_2d=True)
        if not len(z):break
        z=signal.resample_poly(z,12000,fs,axis=0)
        x=np.concatenate((pending,z))
        if len(x)<600:break
        fr=np.lib.stride_tricks.sliding_window_view(x,600,axis=0)[::120]
        pending=x[len(fr)*120:]
        fr=fr-fr.mean(axis=2,keepdims=True)
        db=10*np.log10(1e-14+(fr**2).mean(axis=2))
        win=np.hanning(600)
        power=abs(np.fft.rfft(fr*win,n=2048,axis=-1))**2
        ac=np.fft.irfft(power,axis=-1)[...,:111]
        wc=np.correlate(win,win,'full')[599:710]
        ac=ac*wc[0]/wc/(ac[...,:1]+1e-12)
        peaks=(ac>np.roll(ac,-1,axis=-1))&(ac>=np.roll(ac,1,axis=-1))
        peaks[...,:14]=False;peaks[...,-1]=False
        lag=np.argmax(np.where(peaks,ac-.047*np.log2(1+np.arange(111)/13),0),axis=-1)
        strength=np.take_along_axis(ac,lag[...,None],axis=-1)[...,0]
        cand=(strength>=.68)&(db>-49)&(lag>=24)&(lag<=89)
        ii,ch=np.where(cand)
        p=power[ii,ch]
        bins=2048/lag[ii,ch,None]*np.arange(1,8)
        def amp(bins):
            ix=np.round(bins).astype(int)[:,:,None]+np.arange(-5,6)
            return p[np.arange(len(p))[:,None,None],ix].sum(axis=-1)
        harm=amp(bins)
        noise=(amp(bins+bins[:,:1]/2)+amp(bins-bins[:,:1]/2))/2
        cand[ii,ch]=(((harm>5*noise)&(harm>harm.max(axis=1,keepdims=True)*.001)).sum(axis=1)>=2)&(harm.sum(axis=1)>p.sum(axis=1)*.50)
        lv.extend(db.max(axis=1));vo.extend(np.where(cand,db,-150).max(axis=1))
    return np.array(lv),np.array(vo),round(lo*1000/fs)+offset+25

def rank(lv,vo,t,voice=True):
    if not len(lv):return []
    db=vo if voice else lv
    threshold=-49 if voice else np.clip(np.percentile(db,12)+10,-58,-39)
    idx=np.flatnonzero(db>threshold)
    ans=[]
    for run in np.split(idx,np.where(np.diff(idx)>(24 if voice else 14))[0]+1):
        if len(run)<(10 if voice else 5):continue
        # Robust loudness on active frames, not the amplitude of a single transient.
        ans.append(dict(a=int(t+10*run[0]),b=int(t+10*run[-1]+10),db=round(float(np.percentile(db[run],75)),3),frames=len(run)))
    return sorted(ans,key=lambda r:(-r['db'],r['a']))
def gap_groups(s,l,r,audit):
    # Blank lines and whitespace can separate repeated unpunctuated sounds.
    cuts={l,r}
    for a,b,parts in audit:
        if a>=r or b<=l:continue
        if l<a<r:cuts.add(a)
        k=a
        for kind,t in parts:
            if kind=='body':k+=len(t)
            if kind=='space' and l<k<r:cuts.add(k)
    cuts=sorted(cuts)
    pieces=[]
    for a,b in zip(cuts,cuts[1:]):
        for x in groups(s[a:b]):
            if pieces and not norm(x):pieces[-1]+=x
            elif pieces and not norm(pieces[-1]):pieces[-1]+=x
            else:pieces.append(x)
    return pieces

def choose(pool,n):
    return sorted(sorted(pool,key=lambda z:(-z['db'],z['a']))[:n],key=lambda z:z['a'])

def place(texts,a,b,features,info):
    lv,vo,t=features
    vocal=all(sound(x) for x in texts)
    pool=rank(lv,vo,t,vocal)
    info.update(vocal=vocal,candidates=pool,count=len(texts),selected=[])
    if len(pool)>=len(texts):
        selected=choose(pool,len(texts))
        info['selected']=[z['a'] for z in selected]
        points=[(z['a'],z['b']) for z in selected]
    else:
        # Retain every scripted character when reliable peaks are scarce.
        # Partition the active energy at quiet valleys, never synthesize words.
        info['fallback']=True
        if len(lv)<3 or max(lv)<-58:return []
        w=np.clip((lv-np.clip(np.percentile(lv,12)+10,-58,-45))/19,0,1)
        n=min(len(texts),max(1,(b-a)//440))
        texts=[''.join(chunk) for chunk in np.array_split(texts,n)]
        mass=np.cumsum(w+.13);cuts=[0]
        env=uniform_filter1d(w,7)
        for j in range(1,n):
            c=np.searchsorted(mass,mass[-1]*j/n)
            low=max(cuts[-1]+8,c-len(w)//(4*n))
            high=min(len(w)-(n-j)*8,c+len(w)//(4*n)+1)
            cuts.append(int(low+env[low:high].argmin()) if high>low else min(low,len(w)-(n-j)*8))
        points=[]
        for l,r in zip(cuts,cuts[1:]+[len(w)]):
            active=np.flatnonzero(w[l:r]>.15)
            if not len(active):active=np.arange(r-l)
            points.append((int(t+10*(l+active[0])),int(t+10*(l+active[-1]+1))))
    out=[]
    for i,((x,y),text) in enumerate(zip(points,texts)):
        left=a if not i else (points[i-1][1]+x)//2
        right=b if i+1==len(points) else (points[i+1][0]+y)//2
        u=max(left,x-80)
        v=min(right,max(y+140,u+650))
        if v-u<10:return []
        out.append(dict(a=int(u),b=int(v),s=text,lock=True))
    return out

def pdf_votes(script,text,lines,rows):
    path=Path(script)
    allowed=os.environ.get('HAAS_PDF_SCRIPT')
    if not allowed or not re.fullmatch(r'[a-f0-9]{64}\.pdfh\.txt',path.name) or path.resolve()!=Path(allowed):
        return text,None
    try:
        raw=path.read_bytes().decode('utf8')
        data=json.loads(path.with_suffix('.json').read_text('utf8'))
        key=hashlib.sha256(json.dumps([raw,data],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        if path.name!=key+'.pdfh.txt' or not isinstance(data,dict) or data.get('version')!=1:
            raise ValueError
        groups=data['groups']
        if not isinstance(groups,list) or not groups:
            raise ValueError
        marked=set()
        for group in groups:
            choices,positions=group['choices'],group['positions']
            if not (isinstance(choices,list) and len(choices)>=2 and isinstance(positions,list) and positions
                    and all(isinstance(x,str) and re.fullmatch('[ぁ-ゖァ-ヶ]',x) for x in choices)):
                raise ValueError
            for p in positions:
                if type(p)!=int or not 0<=p<len(raw) or raw[p]!=choices[0] or p in marked:
                    raise ValueError
                marked.add(p)
    except (OSError,ValueError,KeyError,TypeError,RecursionError):
        return text,dict(status='invalid-or-missing')

    # Convert cleaned file offsets to body offsets, excluding metadata and readings.
    offsets={}
    cursor=0
    for start,_,chunks in lines:
        for kind,part in chunks:
            if not raw.startswith(part,cursor):
                return text,dict(status='offset-mismatch')
            if kind=='body':
                for j in range(len(part)):
                    if cursor+j in marked:
                        offsets[cursor+j]=start+j
                start+=len(part)
            cursor+=len(part)
        cursor+=1

    # Require unique bilateral context in both streams. Never use another
    # uncertain character as evidence or count repeated phrases twice.
    uncertain=set(offsets.values())
    normalized=[]
    centers={}
    for i,c in enumerate(text):
        if i in uncertain:
            centers[i]=len(normalized)
            normalized.append('?')
        else:
            normalized.extend(norm(c))
    def windows(stream):
        for i in range(3,len(stream)-3):
            context=stream[i-3:i]+stream[i+1:i+4]
            if '?' not in context and len(set(context))>=3:
                yield i,context
    contexts={}
    from collections import Counter
    counts=Counter()
    for i,ctx in windows(''.join(normalized)):
        counts[ctx]+=1
        if normalized[i]=='?':
            contexts[i]=ctx
    heard=''.join(norm(row['s']) for row in rows)
    wanted=set(contexts.values())
    matches={}
    for i,ctx in windows(heard):
        if ctx in wanted:
            matches[ctx]=heard[i] if ctx not in matches else None
    chars=list(text)
    decisions=[]
    for group in groups:
        options=group['choices']
        kana=list(map(norm,options))
        votes=[0]*len(options)
        targets=[offsets[p] for p in group['positions'] if p in offsets]
        for i in targets:
            ctx=contexts.get(centers[i])
            observed=matches.get(ctx)
            if counts[ctx]==1 and kana.count(observed)==1:
                votes[kana.index(observed)]+=1
        best=max(votes)
        confident=best>=2 and best*4>=sum(votes)*3 and len(set(kana))==len(kana)
        selected=votes.index(best) if confident else 0
        for i in targets:
            chars[i]=options[selected]
        decisions.append(dict(votes=votes,selected=selected,positions=targets,
                              reason='consensus' if confident else 'fallback'))
    return ''.join(chars),dict(status='validated',groups=decisions)

def fuse(wav,script,rows,offset=0):
    s,audit=body(script,rows)
    s,decision=pdf_votes(script,s,audit,rows)
    starts,ends,gaps,ratio,at=align(s,rows,audit)
    details=[];items=[]
    limit=round(1000*len(wav)/wav.samplerate)+offset
    final=max(starts)
    if at<len(s) and norm(s[at:]).strip('っ') and limit-rows[final]['b']>=400:
        ends[final]=at
        gaps[len(rows)]=(at,len(s),rows[final]['b'],limit)
    for i in sorted(set(starts)|set(gaps)):
        if i in gaps:
            l,r,a,b=gaps[i]
            entry=dict(a=a,b=b,l=l,r=r)
            details.append(entry)
            pieces=gap_groups(s,l,r,audit)
            placed=place(pieces,a,b,segments(wav,a,b,offset),entry)
            if placed:items.extend(placed)
            elif items:items[-1]['s']+=s[l:r]
            else:starts[i]=l
        if i in starts:
            items.append(dict(a=rows[i]['a'],b=rows[i]['b'],s=s[starts[i]:ends[i]],lock=False))
    if ''.join(x['s'] for x in items)!=s:raise ValueError('script round trip failed')
    check(items,limit)
    info=dict(coverage=ratio,anchors=len(starts),raw=len(rows),chars=len(s),gaps=details,lines=audit)
    if decision:
        info['pdfHints']=decision
    return items,info

def check(items,limit):
    last=0
    for c in items:
        if not (last<=c['a']<c['b']<=limit+1 and c['s'].strip()):raise ValueError('bad cue at '+str(c['a']))
        last=c['b']

def run(job):
    if job.get('mode')=='bank':
        from optional_fill import build
        return build(job)
    rows=job['rows']
    with sf.SoundFile(job['wav']) as wav:
        items,info=fuse(wav,job['script'],rows,job.get('offset',0))
        if job.get('mode')=='full':
            from optional_fill import augment
            items=augment(wav,job,items,info)
            check(items,round(1000*len(wav)/wav.samplerate)+job.get('offset',0))
    if job.get('audit'):
        if 'pdfHints' in info:
            info['lines']=[[a,b] for a,b,_ in info['lines']]
        Path(job['audit']).write_text(json.dumps(info,ensure_ascii=False),encoding='utf8')
    Path(job['result']).write_text(json.dumps(items,ensure_ascii=False),encoding='utf8')
    report='anchors=%d/%d script=%d gaps=%d ranked=%d fallback=%d extra=%d'%(
        info['anchors'],len(rows),info['chars'],len(info['gaps']),
        sum(bool(x['selected']) for x in info['gaps']),sum(bool(x.get('fallback')) for x in info['gaps']),info.get('extra',0))
    if 'pdfHints' in info:
        decision=info['pdfHints']
        groups=decision.get('groups',[])
        report+=' pdf=%s changed=%d fallbackGroups=%d'%(
            decision['status'],sum(len(g['positions']) for g in groups if g['selected']),
            sum(g['reason']=='fallback' for g in groups))
    print(report)
if __name__=='__main__':
    run(json.loads(Path(sys.argv[1]).read_text('utf-8-sig')))
