"""Local discovery. Only an explicit file or a dropped directory becomes a target."""
import os
import re
import unicodedata
import uuid
from collections import Counter, defaultdict
from storage import Path

import prepare_script as prep
from storage import inside, digest, write
import vtt_core as vtt

MEDIA=set('mp3 wav flac m4a aac ogg wma mp4 mkv avi mov webm flv wmv'.split())
IGNORE=re.compile(r'^(?:\.|输出$|backups?$|temp$|tmp$|outputs?$|sample|preview|试听|試聴|备份|旧译|旧字幕|readme|说明|必読|注意事項)',re.I)
VARIANT=re.compile(r'(?:wav|flac|mp3|ogg|aac|m4a|(?:se|bgm|効果音|音效|特效)(?:有り?|あり|なし|無し?|off|on)|(?:无|有|無|no)(?:se|bgm|特效|音效)|(?:\d+(?:\.\d+)?(?:khz|hz|bit|kbps)))',re.I)
MARK=r'(?:track|トラック|part|tr|第|chapter|#)'
INDEX=re.compile(r'(?:^\s*[\[【(]?\s*(?:(?:台本|脚本|script)[\s_.-]*)?|(?='+MARK+r'))'
                 +MARK+r'?[\s_.#-]*(\d{1,6})(?!\d|(?:khz|hz|bit|kbps))\s*[話回章軌轨]?[\]】)]?',re.I)
TAIL=re.compile(r'[\s_.\-【\[(]+(\d{1,4})[\]】)]?$')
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

def identity(text):
    text=VARIANT.sub('',norm(text)).strip()
    text=re.sub(r'(?:台本|脚本|script|テキスト|セリフ|字幕)$','',text).strip(' _.-')
    match=INDEX.search(text) or TAIL.search(text)
    if not match:
        return None,basic(text)
    return int(match[1]),basic(text[:match.start()]+text[match.end():])

def number(text):
    return identity(text)[0]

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

def script_text(path, reader=None):
    if path.suffix.lower()=='.txt':
        return prep.read_txt(path,None)[0]
    return (reader or prep.PdfReader()).read(path)

def sections(text):
    lines=text.splitlines()
    heads=[(i,int(m[1])) for i,line in enumerate(lines) if (m:=CHAPTER.match(norm(line)))]
    if not heads:
        return [(None,0,len(lines))]
    return [(n,i+1,heads[j+1][0] if j+1<len(heads) else len(lines)) for j,(i,n) in enumerate(heads)]

def related(track,docs,home,explicit=False):
    by_number=number(track['title'])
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
        yield p,label,exact,n,group

def candidates(track,docs,home,explicit=False,cache=None,reader=None,snapshots=None,*,matches=None):
    # Cache within a single scan only. A shared PDF can cover dozens of tracks.
    if cache is None:
        cache={}
    by_number=number(track['title'])
    best=[]
    rank=100
    if matches is None:
        matches=related(track,docs,home,explicit)
    for p,label,exact,n,group,*confidence in matches:
        fmt=2 if p.suffix.lower()=='.pdf' else 0
        if fmt>rank and not explicit:
            continue
        if p not in cache:
            try:
                text=script_text(p,reader)
                metadata={}
                if fmt and snapshots is not None:
                    # Keep chapter offsets tied to the exact text seen at import.
                    key=digest(text)
                    write(snapshots/(key+'.pdf.txt'),text)
                    metadata['pdfText']=key
                hints=dict(getattr(reader,'hints',{})) if fmt else {}
                fallback=str.maketrans({k:v[0] for k,v in hints.items()})
                cache[p]=(text.splitlines(),sections(text),metadata,hints,fallback)
            except Exception as exc:
                cache[p]=str(exc)[:200] if fmt else '无法提取正文，请选择其他台本或明确选择无台本'
        if isinstance(cache[p],str):
            if rank>=fmt:
                if rank>fmt:
                    best=[]
                rank=fmt
                best.append(dict(path=str(p),hint=cache[p],invalid=True))
            continue
        lines,chunks,metadata,hints,fallback=cache[p]
        for ch,start,end in chunks:
            if not explicit and ch is not None and ch!=by_number:
                continue
            if not explicit and not exact and ch is None and n is None and not confidence:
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
            heading=chapter_title(lines[start-1].translate(fallback)) if ch is not None else ''
            item=dict(metadata)
            if hints and 'pdfText' in item:
                local={k:v for k,v in hints.items() if k in part}
                if local:
                    item['pdfHints']=local
            preview=part[:82].translate(fallback)
            review=bool(fmt and '�' in part)
            if review:
                preview='【含未恢复字符 �，请人工检查】'+preview
            uncertain=confidence[0] if confidence else not explicit and (
                bool(track['branch'] and not group and not exact) or
                (not exact and n is not None and basic(label).strip('0123456789') not in ('','台本','track','トラック','tr','第')))
            best.append(dict(path=str(p),start=start,end=end,hint=preview,chapter=ch,title=heading,**item,
                             uncertain=review or uncertain))
    return best

def attach(track,choices):
    track['scripts']=choices
    track['pick']=(-1 if not choices else 0 if len(choices)==1 and not choices[0].get('invalid')
                   and not choices[0].get('uncertain') else -2)

def paths_in(folder):
    for d,dirs,files in Path(folder).walk():
        dirs[:]=sorted(s for s in dirs if not IGNORE.search(s) and not (Path(d)/s).is_junction() and not (Path(d)/s).is_symlink())
        for name in sorted(files):
            p=Path(d)/name
            if not IGNORE.search(name) and not p.is_symlink():
                yield p

def stem(path):
    return re.sub(r'\.(ja|jp|ja-jp|haas)$','',path.stem,flags=re.I)

def source_for(p):
    for q in (p.with_suffix('.ja.vtt'),p.with_suffix('.jp.vtt'),p.with_suffix('.ja-jp.vtt'),p.with_suffix('.haas.vtt'),p.with_suffix('.vtt')):
        if q.is_file() and not q.is_symlink():
            try:
                s=q.read_text('utf-8-sig')
                if vtt.CHAPTER not in s and (re.search('[ぁ-ヿ]',s) or q.name.lower().endswith('.ja.vtt')):
                    vtt.parse(s)
                    return str(q)
            except (ValueError,OSError):
                pass
    return ''

SCRIPT_DIR=re.compile(r'台本|脚本|シナリオ|小説|テキスト|台詞|セリフ|scripts?|^txt$|^pdf$|字幕',re.I)
SKIP_DOC=re.compile(r'説明|说明|注意事項|必読|お読み|はじめに|read[ _-]?me|利用規約|クレジット|あとがき|目次|宣伝|広告|表紙|アンケート|license|credits?|track[ _-]?list|作品紹介|跟踪日志|更新履歴|変更履歴|changelog|角色|曲目表|トラックリスト|キャラクター紹介',re.I)
SHARED=re.compile(r'台本|脚本|script|セリフ|全編|合集|台詞|テキスト|シナリオ',re.I)

def natural(name):
    return tuple(int(x) if i%2 else x for i,x in enumerate(re.split(r'(\d+)',norm(name))))

def work_root(path):
    # Ascend only through recognizable audio/version directories.
    for _ in range(2):
        if path.parent==path.parent.parent or basic(path.name) not in ('','本編','正篇','音声','audio','本篇','main'):
            break
        if not basic(path.name) and not VARIANT.search(norm(path.name)):
            break
        path=path.parent
    return path

def entries(folder):
    try:
        return sorted((p for p in folder.iterdir() if not IGNORE.search(norm(p.name))
                       and not p.is_symlink() and not p.is_junction()),key=lambda p:natural(p.name))
    except OSError:
        return []

def collections(root,manual,local,excluded=()):
    """Keep each directory and format independent, including parallel TXT/PDF editions."""
    def visit(folder,depth,marked):
        children=entries(folder)
        if depth and folder not in local and any(p.suffix[1:].lower() in MEDIA for p in children):
            return
        sets=defaultdict(list)
        for p in children:
            if SKIP_DOC.search(norm(p.name)):
                continue
            if p.suffix.lower() in ('.txt','.pdf') and p.is_file():
                sets[p.suffix.lower()].append(p)
            elif depth<3 and p.is_dir() and p not in local and p not in excluded and not re.search('特典|ボーナス|bonus',p.name,re.I):
                named=bool(SCRIPT_DIR.search(norm(p.name)))
                if named or (depth==0 and (manual or not re.match(r'(?:RJ|GI|VJ)\d+',p.name,re.I))):
                    yield from visit(p,depth+1,marked or named)
        for docs in sets.values():
            yield docs,marked or manual,folder in local or folder==root
    yield from visit(root,0,False)
    for folder in sorted(local-{root}):
        yield from visit(folder,1,False)

def auto_sets(root,local,excluded):
    yield from collections(root,False,local,excluded)
    # A single file in an arbitrarily named audio folder has no imported work
    # boundary. Probe only conventional sibling paths, never list its parent.
    if not excluded and root in local and root.parent!=root and not re.match(r'(?:RJ|GI|VJ)\d+',root.name,re.I):
        for name in ('台本','脚本','script','scripts','テキスト','TXT','PDF','字幕','元になった小説'):
            sibling=root.parent/name
            if (sibling!=root and sibling not in excluded and sibling.is_dir()
                    and not sibling.is_symlink() and not sibling.is_junction()):
                yield from collections(sibling,True,set())

def proposals(tracks,sets,all_titles):
    keys=[identity(t['title']) for t in tracks]
    counts=Counter(n for n,_ in keys)
    full_counts=Counter(number(name) for name in all_titles)
    titles=Counter(title for _,title in keys if title)
    order=sorted(range(len(tracks)),key=lambda i:natural(tracks[i]['title']))
    result=[[] for _ in tracks]
    for docs,marked,local in sets:
        labels=[re.sub(r'\.(script|台本)$','',p.stem,flags=re.I) for p in docs]
        ids=[identity(label) for label in labels]
        nums=Counter(n for n,_ in ids)
        equal=len(docs)==len(all_titles) and (marked or len(docs)>1)
        aligned=None not in nums and nums==full_counts and max(nums.values())==1
        if not (marked or local or equal):
            continue
        # Never fill gaps in a partially numbered set by shifting later files.
        positional=equal and len(docs)==len(tracks) and (
            nums[None]==len(docs) or
            (counts[None]==len(tracks) and None not in nums and max(nums.values())==1))
        for pos,i in enumerate(order):
            t=tracks[i]
            n,title=keys[i]
            for j,(p,label,(m,name)) in enumerate(zip(docs,labels,ids)):
                if m is not None and n is not None and m!=n:
                    continue
                exact=bool(basic(label)) and basic(label)==basic(t['title'])
                same=bool(title and name==title)
                row=(p,label,exact,m,t.get('branch',''))
                if exact or same:
                    uncertain=not exact and titles[title]>1 and m is None
                    score=0 if exact else 1
                elif m is not None and m==n:
                    if not (local or marked or aligned):
                        continue
                    strong=marked or (aligned and equal)
                    uncertain=counts[n]>1 or full_counts[n]>1 or (bool(name) and not strong)
                    score=2
                else:
                    if m is None and (SHARED.search(label) or (marked and len(docs)==1 and not positional)):
                        # Check shared chapters before considering a positional hint.
                        result[i].append((4,row))
                    if positional and j==pos and name not in titles:
                        result[i].append((5,row+(True,)))
                    continue
                if m is not None and nums[m]>1 and n==m:
                    score,uncertain=2,True
                result[i].append((score,row+(uncertain,)))
    return result

def _match(tracks,folder,reader,snapshots,imported=None,supplied=()):
    grouped=defaultdict(list)
    for i,t in enumerate(tracks):
        parent=Path(t['versions'][0]['path']).parent if t.get('versions') else None
        root=work_root(parent) if parent else None
        grouped[root,t.get('branch','')].append(i)
    plans=[[] for _ in tracks]
    manual=folder is not None
    selected=list(collections(folder,True,set())) if manual else None
    for (root,part),indices in grouped.items():
        batch=[tracks[i] for i in indices]
        local={Path(v['path']).parent for t in batch for v in t.get('versions',[])}
        names={basic(t['title']):t['title'] for t in batch}
        for d in local:
            for p in entries(d):
                if p.suffix[1:].lower() in MEDIA:
                    names.setdefault(basic(p.stem),p.stem)
        # An explicitly imported work can name its only audio branch arbitrarily.
        if imported and len(grouped)==1 and root.parent==imported:
            root=imported
        excluded={other for other,_ in grouped if other!=root}
        sets=selected if manual else auto_sets(root,local,excluded)
        if manual and len(grouped)>1:
            sets=[entry for entry in selected if branch(entry[0][0],folder)==part]
        if supplied:
            # Explicit files can live outside the discovery boundary. Do not scan
            # their neighbours or count a file twice when it was also discovered.
            sets=[entry for entry in sets if entry[1] or entry[2] or
                  len(entry[0])==len(names)>1]
            known={p for docs,_,_ in sets for p in docs}
            extra=defaultdict(list)
            for p in supplied:
                if p not in known and (len(grouped)==1 or p.is_relative_to(root)):
                    extra[p.parent,p.suffix.lower()].append(p)
            sets.extend((sorted(docs,key=lambda p:natural(p.name)),True,False)
                        for docs in extra.values())
        for i,plan in zip(indices,proposals(batch,sets,names.values())):
            plans[i]=plan
    cache={}
    output=[[] for _ in tracks]
    fallback=[[] for _ in tracks]
    for ext in ('.txt','.pdf'):
        pending={}
        for i,plan in enumerate(plans):
            if output[i]:
                continue
            rows=sorted(((score,row) for score,row in plan if row[0].suffix.lower()==ext),
                        key=lambda pair:pair[0])
            if any(not item.get('invalid') for item in fallback[i]):
                rows=[pair for pair in rows if pair[0]<5]
            if rows:
                pending[i]=rows
        if ext=='.pdf' and pending:
            reader=reader or prep.PdfReader()
            refs=list(dict.fromkeys(row[0] for rows in pending.values() for _,row in rows))
            if len(refs)>1:
                reader.prime(refs)
        for i,rows in pending.items():
            for score in sorted({score for score,_ in rows}):
                matches=[row for rank,row in rows if rank==score]
                choices=candidates(tracks[i],[],folder,cache=cache,reader=reader,
                                   snapshots=snapshots,matches=matches)
                if not choices:
                    continue
                if all(item.get('invalid') for item in choices):
                    if not fallback[i]:
                        fallback[i]=choices
                elif score==5:
                    fallback[i]=choices
                elif (not any(not item.get('invalid') for item in fallback[i]) or
                      any(not item.get('uncertain') and not item.get('invalid') for item in choices)):
                    output[i]=choices
                    break
    return [best or weak for best,weak in zip(output,fallback)]

def match_script_folder(tracks: list[dict],folder: Path,reader: prep.PdfReader,snapshots: Path) -> list[list[dict]]:
    """Return choices in input order. Only the caller attaches them to live tracks."""
    folder=Path(folder)
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        raise ValueError('请选择有效的台本文件夹')
    return _match(tracks,folder,reader,snapshots)

def discover(inputs,defaults,reader=None,cache_root=None):
    items=[Path(p).resolve(strict=True) for p in inputs]
    single=len(items)==1 and items[0].is_dir()
    home=items[0] if single else Path(os.path.commonpath([str(p.parent) for p in items]))
    files=list(paths_in(home)) if single else items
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
    job_id=uuid.uuid4().hex
    snapshots=cache_root/job_id/'scripts' if cache_root is not None else None
    supplied=[] if single else list(dict.fromkeys(p for p in items if p.suffix.lower() in ('.txt','.pdf')))
    for track,choices in zip(tracks,_match(tracks,None,reader,snapshots,home if single else None,supplied)):
        attach(track,choices)
    return dict(id=job_id,title=home.name if single or len(items)>1 else items[0].stem,
                home=str(home),tracks=tracks,options={**defaults,'mode':defaults['mode'] if media else 'translate'},
                status='draft',phase='准备就绪',outputs=[],error='',ready=0)

def plan(job,config):
    opt=job['options']
    fmt=opt['format']
    if fmt not in ('vtt','lrc','ass'):
        raise ValueError('请选择输出格式')
    if opt['mode'] not in ('asr','both','translate') or opt['style'] not in ('restore','polish') or opt['device'] not in ('auto','cpu','vulkan'):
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
            v['shortened']=shortened(target,Path(v['target']))

def shortened(original,target):
    return not target.name.startswith(original.stem+'.')

def output_name(path,extra):
    tail=extra+path.suffix
    raw=path.stem.encode('utf-16-le')
    if len(raw)+len(tail.encode('utf-16-le'))<=510:
        return path.stem+tail
    tail='-'+digest(path.stem)[:12]+tail
    # Discard a split surrogate pair at the boundary, never half an emoji.
    return raw[:510-len(tail.encode('utf-16-le'))].decode('utf-16-le','ignore')+tail

def available(path,data,japanese):
    suffix='.ja' if japanese else '.zh-CN'
    for n in range(10000):
        extra='' if n==0 else suffix if n==1 else suffix+'.'+str(n)
        p=path.with_name(output_name(path,extra))
        if not os.path.lexists(p) or (data is not None and p.is_file() and not p.is_symlink() and p.read_bytes()==data):
            return p
    raise ValueError('目标目录同名文件过多')
