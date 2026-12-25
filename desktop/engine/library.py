"""Local discovery. Only an explicit file or a dropped directory becomes a target."""
import os
import re
import unicodedata
import uuid
from pathlib import Path

import prepare_script as prep
from storage import inside
import vtt_core as vtt

MEDIA=set('mp3 wav flac m4a aac ogg wma mp4 mkv avi mov webm flv wmv'.split())
IGNORE=re.compile(r'^(?:\.|输出$|backups?$|temp$|tmp$|outputs?$|sample|preview|试听|試聴|备份|旧译|旧字幕|readme|说明|必読|注意事項)',re.I)
VARIANT=re.compile(r'(?:wav|flac|mp3|ogg|aac|m4a|(?:se|bgm|効果音|音效|特效)(?:有り?|あり|なし|無し?|off|on)|(?:无|有|無|no)(?:se|bgm|特效|音效)|(?:\d+(?:\.\d+)?(?:khz|hz|bit|kbps)))',re.I)
HEAD=re.compile(r'^\s*[\[【(]?\s*(?:track|トラック|part|tr|第|台本|#)?[ _.-]*0*(\d+)(?!\d)',re.I)
CHAPTER=re.compile(r'^\s*[\[【(]?\s*(?:track|トラック|part|第|chapter|#)[ _.-]*0*(\d+)(?!\d)',re.I)
TITLE_PREFIX=re.compile(
    r'^[\[【(（［]?\s*(?:track|トラック|part|tr|第|chapter|#)?'
    r'[ _.-]*[0-9０-９]+(?:\s*[話回章軌轨](?![0-9０-９])|[\]】)）］]+|[\s._、:：\-－]+|$)',
    re.I)
TITLE_SUFFIX=re.compile(r'[\[【(（［]([^]】)）］]+)[\]】)）］]')
def norm(text):
    return unicodedata.normalize('NFKC',text).casefold()

def basic(text):
    return re.sub(r'[\W_]+','',VARIANT.sub('',norm(text)))

def number(text):
    match=HEAD.match(norm(text))
    return int(match[1]) if match else None

def chapter_title(text):
    """Strip track numbering and common version markers from a title candidate."""
    if VARIANT.fullmatch(re.sub(r'\s+','',norm(text))):
        return ''
    text=TITLE_PREFIX.sub('',text.strip())
    text=TITLE_SUFFIX.sub(lambda m:'' if VARIANT.fullmatch(re.sub(r'\s+','',norm(m[1]))) else m[0],text)
    text=text.strip(' ._-－・、:：')
    if (not text or len(text)>240 or any(c in text for c in '\r\n\0')
            or '-->' in text or not any(c.isalpha() for c in text)
            or VARIANT.fullmatch(re.sub(r'\s+','',norm(text)))
            or norm(text) in ('track','トラック','chapter','part','untitled','無題','未命名','（未命名）')):
        return ''
    return text

def branch(path,root):
    parts=path.parent.relative_to(root).parts if path.parent.is_relative_to(root) else ()
    return '/'.join(n for part in parts if (n:=basic(part)) and n not in ('script','scripts','台本','台詞','テキスト','音声','audio','txt','pdf','字幕','vtt','本編','正篇'))

def script_text(path):
    if path.suffix.lower()=='.txt':
        return prep.read_txt(path,None)[0]
    pages,_,flags,_=prep.pdf(path,'pypdf')
    if flags:
        raise ValueError('PDF 缺字或版面不明确，请提供分轨 TXT')
    return '\n'.join(pages)

def sections(text):
    lines=text.splitlines()
    heads=[(i,int(m[1])) for i,line in enumerate(lines) if (m:=CHAPTER.match(norm(line)))]
    if not heads:
        return [(None,0,len(lines))]
    return [(n,i+1,heads[j+1][0] if j+1<len(heads) else len(lines)) for j,(i,n) in enumerate(heads)]

def candidates(track,docs,home,explicit=False,cache=None):
    # Cache within a single scan only. A shared PDF can cover dozens of tracks.
    if cache is None:
        cache={}
    by_number=number(track['title'])
    best=[]
    rank=100
    for doc in docs:
        p=Path(doc)
        label=re.sub(r'\.(script|台本)$','',p.stem,flags=re.I)
        exact=basic(label)==basic(track['title'])
        n=number(label)
        group=branch(p,home)
        if not explicit and ((group and group!=track['branch']) or
               (not exact and n is not None and n!=by_number)):
            continue
        if not explicit and not exact and n is None and not re.search(r'台本|脚本|script|セリフ|全編|合集|台詞|テキスト',str(p.parent.name+'/'+p.name),re.I):
            continue
        fmt=2 if p.suffix.lower()=='.pdf' else 0
        if fmt>rank and not explicit:
            continue
        if p not in cache:
            try:
                text=script_text(p)
                cache[p]=(text.splitlines(),sections(text))
            except Exception:
                cache[p]=None
        if cache[p] is None:
            if rank>=fmt:
                if rank>fmt:
                    best=[]
                rank=fmt
                best.append(dict(path=str(p),hint='无法提取正文，请选择其他台本或明确选择无台本',invalid=True))
            continue
        lines,chunks=cache[p]
        for ch,start,end in chunks:
            if not explicit and ch is not None and ch!=by_number:
                continue
            if not explicit and not exact and ch is None and n is None:
                continue
            score=fmt+int(len(chunks)>1)
            if score>rank:
                continue
            part='\n'.join(lines[start:end]).strip()
            if not part:
                continue
            if score<rank:
                best=[]
                rank=score
            # Only an explicit inline chapter heading is title evidence.
            heading=chapter_title(lines[start-1]) if ch is not None else ''
            best.append(dict(path=str(p),start=start,end=end,hint=part[:82],chapter=ch,title=heading,
                             uncertain=not explicit and (bool(track['branch'] and not group and not exact) or
                             (not exact and n is not None and basic(label).strip('0123456789') not in ('','台本','track','トラック','tr','第')))))
    return best

def attach(track,choices):
    track['scripts']=choices
    track['pick']=(-1 if not choices else 0 if len(choices)==1 and not choices[0].get('invalid')
                   and not choices[0].get('uncertain') else -2)

def paths_in(folder):
    for d,dirs,files in os.walk(folder):
        dirs[:]=sorted(s for s in dirs if not IGNORE.search(s) and not (Path(d)/s).is_junction() and not (Path(d)/s).is_symlink())
        for name in sorted(files):
            p=Path(d)/name
            if not IGNORE.search(name) and not p.is_symlink():
                yield p

def stem(path):
    return re.sub(r'\.(ja|jp|ja-jp|haas)$','',path.stem,flags=re.I)

def source_for(p):
    for q in (p.with_suffix('.ja.vtt'),p.with_suffix('.jp.vtt'),p.with_suffix('.ja-jp.vtt'),p.with_suffix('.haas.vtt'),p.with_suffix('.vtt')):
        if q.is_file():
            try:
                s=q.read_text('utf-8-sig')
                if vtt.CHAPTER not in s and (re.search('[ぁ-ヿ]',s) or q.name.lower().endswith('.ja.vtt')):
                    vtt.parse(s)
                    return str(q)
            except (ValueError,OSError):
                pass
    return ''

def discover(inputs,defaults):
    items=[Path(p).resolve(strict=True) for p in inputs]
    single=len(items)==1 and items[0].is_dir()
    home=items[0] if single else Path(os.path.commonpath([p.parent for p in items]))
    files=list(paths_in(home)) if single else items
    docs=[p for p in files if p.suffix.lower() in ('.txt','.pdf')]
    if not single:
        for d in {p.parent for p in items}:
            for base in (d,d/'台本',d/'script',d.parent/'台本',d.parent/'script'):
                if base.is_dir():
                    docs.extend(p for p in base.iterdir() if p.is_file() and p.suffix.lower() in ('.txt','.pdf') and not IGNORE.search(p.name))
    docs=sorted(set(docs), key=lambda p:(p.suffix.lower()=='.pdf',str(p)))
    media=[p for p in files if p.suffix[1:].lower() in MEDIA]
    subs=[p for p in files if p.suffix.lower()=='.vtt' and not re.search(r'\.(?:zh|zh-cn|cn)(?:\.\d+)?\.vtt$',p.name,re.I)]
    matched={(branch(p,home),basic(p.stem)) for p in media}
    chosen=media+[p for p in subs if (branch(p,home),basic(stem(p))) not in matched
                  and (not media or p.name.lower().endswith(('.ja.vtt','.jp.vtt','.ja-jp.vtt')) or not single)]
    if not chosen:
        raise ValueError('未找到支持的音声或日语 VTT')
    groups={}
    for p in dict.fromkeys(chosen):
        part=branch(p,home)
        is_audio=p.suffix.lower()!='.vtt'
        title=p.stem if is_audio else stem(p)
        key=(part,basic(title) or title)
        if key not in groups:
            groups[key]=dict(title=title,branch=part,versions=[],state='准备就绪',progress=0)
        sub=source_for(p) if is_audio else str(p)
        if not sub and is_audio:
            near=[q for q in subs if branch(q,home)==part and basic(stem(q))==basic(title) and q.name.lower().endswith('.ja.vtt')]
            if len(near)==1 and sum(basic(x.stem)==basic(title) for x in media)==1:
                sub=str(near[0])
        groups[key]['versions'].append(dict(path=str(p),source=sub))
    tracks=sorted(groups.values(),key=lambda t:(t['branch'],number(t['title']) or 0,t['title']))
    cache={}
    for t in tracks:
        attach(t,candidates(t,docs,home,cache=cache))
    return dict(id=uuid.uuid4().hex,title=home.name if single or len(items)>1 else items[0].stem,
                home=str(home),tracks=tracks,options={**defaults,'mode':defaults['mode'] if media else 'translate'},
                status='draft',phase='准备就绪',outputs=[],error='',ready=0)

def plan(job,config):
    opt=job['options']
    fmt=opt['format']
    if fmt not in ('vtt','lrc','ass'):
        raise ValueError('请选择输出格式')
    if opt['mode'] not in ('asr','both','translate') or opt['style'] not in ('restore','polish') or opt['device'] not in ('auto','cpu','cuda','vulkan'):
        raise ValueError('请检查处理选项')
    if opt['save']=='mapped' and (not config['library'] or not config['mapped']):
        raise ValueError('请先在设置里选择音声库和字幕库')
    if opt['save']=='custom' and not opt.get('target'):
        raise ValueError('请选择本次输出目录')
    if opt['save'] not in ('beside','mapped','custom'):
        raise ValueError('请指定保存方式')
    for dest in ([config['library'],config['mapped']] if opt['save']=='mapped' else [opt['target']] if opt['save']=='custom' else []):
        if not Path(dest).is_absolute():
            raise ValueError('请使用完整的输出或映射目录路径')
    used=set()
    for t in job['tracks']:
        for v in t['versions']:
            p=Path(v['path'])
            if opt['mode']=='asr' and p.suffix.lower()=='.vtt':
                raise ValueError('作品含独立的日语 VTT，请选择翻译或单独导入原音')
            if opt['mode']=='translate' and not v.get('source'):
                raise ValueError('缺少日语 VTT · '+p.name)
            folder=p.parent
            if opt['save']=='mapped':
                root=Path(config['library'])
                if not inside(p,root):
                    raise ValueError('原音位于映射范围外，请选择其他保存方式')
                folder=Path(config['mapped'])/p.parent.relative_to(root)
            elif opt['save']=='custom':
                folder=Path(opt['target'])/p.parent.relative_to(job['home'])
            base=stem(p) if p.suffix.lower()=='.vtt' else p.stem
            target=folder/(base+'.'+fmt)
            if target in used:
                target=folder/(base+p.suffix+'.'+fmt)
            if target in used:
                raise ValueError('多个音轨输出路径相同，请检查版本目录')
            used.add(target)
            v['base']=str(target)
            v['target']=str(available(target,None,opt['mode']=='asr'))

def available(path,data,japanese):
    suffix='.ja' if japanese else '.zh-CN'
    for n in range(10000):
        extra='' if n==0 else suffix if n==1 else suffix+'.'+str(n)
        p=path.with_name(path.stem+extra+path.suffix)
        if not os.path.lexists(p) or (data is not None and p.is_file() and not p.is_symlink() and p.read_bytes()==data):
            return p
    raise ValueError('目标目录同名文件过多')
