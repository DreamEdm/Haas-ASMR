import hashlib
import os
from storage import Path
import re
import subprocess
import time
import uuid
import unicodedata

import library
import prepare_script
import translation
import vtt_core as vtt
from gateway import Gateway
from render import render
from storage import ROOT, digest, fingerprint, write, save

def run_haas(work,device,args,report):
    exe=ROOT/'bin'/'Haas-DesktopWorker.exe'
    if not exe.exists():
        raise ValueError('缺少桌面转录组件，请完整解压发行包')
    work.mkdir(exist_ok=True,parents=True)
    cmd=[exe,'--output-dir',work,'--'+device,'--formats','vtt',*map(str,args)]
    # Keep transient decoder files within the managed task, including after interruption.
    audio=next(p for p in work.parents if p.name in ('bank','ja')).parent/'audio'
    audio.mkdir(parents=True,exist_ok=True)
    env={**os.environ,'TEMP':str(audio),'TMP':str(audio)}
    env.pop('HAAS_PDF_SCRIPT',None)
    if '--script' in args:
        script=Path(args[args.index('--script')+1])
        if script.name.endswith('.pdfh.txt'):
            env['HAAS_PDF_SCRIPT']=str(script.resolve())
    with subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW) as p:
        detail=[]
        stage='转录中'
        labels={'vulkan':'Vulkan','cpu':'CPU'}
        for row in p.stdout:
            detail.append(row.strip())
            backend=re.match(r'启动后端 (vulkan|cpu)$',row.strip())
            if backend:
                label=labels[backend[1]]
                stage='转录中 · '+label
                report('启动 '+label,0)
            elif row.startswith('READY '):
                report(stage,0)
            download=re.search(r'下载模型 ([0-9]+)%',row)
            if download:
                report('下载日语模型',int(download[1])/100)
            match=re.search(r'进度 ([0-9.]+)/([0-9.]+)s',row)
            if match:
                report(stage,min(.98,float(match[1])/max(.01,float(match[2]))))
        if p.wait():
            raise ValueError(' · '.join(detail[-4:])[:530] or 'Haas 转录失败')
        return next((x[4:] for x in detail if x.startswith('后处理 ') and 'anchor' in x),'')

def pdf_defaults(text,hints):
    if not isinstance(hints,dict) or not hints:
        return text,[]
    chars=list(text)
    groups={}
    for i,c in enumerate(text):
        if c not in hints or unicodedata.category(c)!='Co':
            continue
        choices=hints[c]
        if not isinstance(choices,list) or not choices or not all(
                isinstance(x,str) and re.fullmatch('[ぁ-ゖァ-ヶ]',x) for x in choices):
            chars[i]='�'
            continue
        chars[i]=choices[0]
        if len(choices)>1:
            groups.setdefault(c,dict(choices=choices,positions=[]))['positions'].append(i)
    return ''.join(chars),list(groups.values())

def script_for(track,cache):
    idx=track['pick']
    if idx==-1:
        return None
    if idx<0 or idx>=len(track['scripts']):
        raise ValueError('请确认台本')
    item=track['scripts'][idx]
    src=Path(item['path'])
    key=item.get('pdfText')
    if key:
        if not re.fullmatch('[0-9a-f]{64}',key):
            raise ValueError('台本缓存标识无效，请重新选择 PDF')
        snapshot=cache/'scripts'/(key+'.pdf.txt')
        body=snapshot.read_bytes().decode('utf8') if snapshot.is_file() else ''
        if digest(body)!=key:
            raise ValueError('台本缓存缺失或已变化，请重新选择 PDF')
    else:
        body=library.script_text(src)
    text=body.splitlines()[item['start']:item['end']]
    hints=item.get('pdfHints') if key else None
    prefix=re.compile(r'^[A-CＡ-Ｃ]\s*[:：]\s*')
    output=[]
    audit=[]
    for n,line in enumerate(text,item['start']+1):
        cleaned,why=prepare_script.transform(line,prefix)
        output.append(cleaned)
        if cleaned!=line or why or prepare_script.REVIEW.search(cleaned):
            # Hinted lines still contain temporary glyphs until offsets are final.
            entry=dict(line=n,changes=why)
            if not hints:
                entry.update(before=line,after=cleaned)
            audit.append(entry)
    result='\n'.join(line for line in output if line.strip())
    if not result.strip():
        raise ValueError('台本清洗后为空，请检查分轨对应关系')
    groups=[]
    if hints:
        result,groups=pdf_defaults(result,hints)
    dest=cache/'scripts'/(digest(result)+'.txt')
    if groups:
        data=dict(version=1,groups=groups)
        dest=cache/'scripts'/(digest([result,data])+'.pdfh.txt')
        save(dest.with_suffix('.json'),data)
    if not dest.exists():
        write(dest,result)
    save(dest.with_suffix('.audit.json'),audit)
    return dest

def matching_audio(first,other):
    if first==other or os.path.samefile(first,other):
        return True
    def probe(p):
        exe=ROOT/'bin'/'ffprobe.exe'
        cmd=[exe,'-protocol_whitelist','file,pipe','-v','error','-show_entries','format=duration','-of','csv=p=0',p]
        return float(subprocess.check_output(cmd,creationflags=subprocess.CREATE_NO_WINDOW,stderr=subprocess.DEVNULL))
    def sample(p,start):
        exe=ROOT/'bin'/'ffmpeg.exe'
        return subprocess.check_output([exe,'-protocol_whitelist','file,pipe','-nostdin','-v','error','-ss',str(start),'-i',p,'-t','4',
                '-vn','-ac','1','-ar','8000','-f','s16le','-'],creationflags=subprocess.CREATE_NO_WINDOW,stderr=subprocess.DEVNULL)
    try:
        length=probe(first)
        if abs(probe(other)-length)>.025:
            return False
        for start in (0,max(0,length/2-2),max(0,length-4)):
            a=sample(first,start)
            b=sample(other,start)
            if not a or len(a)!=len(b) or not any(a):
                return False
            if a==b:
                continue
            import array,math
            a=array.array('h',a)
            b=array.array('h',b)
            energy=math.sqrt(sum(x*x for x in a)*sum(x*x for x in b))
            if not energy or sum(x*y for x,y in zip(a,b))/energy<.98:
                return False
        return True
    except (OSError,ValueError,subprocess.CalledProcessError):
        return False

def make_ja(job,t,v,scripts,cache,report):
    opt=job['options']
    p=Path(v['path'])
    script=scripts[id(t)]
    if v['source'] and opt['mode']!='asr':
        src=Path(v['source'])
        result=src.read_text('utf-8-sig')
        vtt.parse(result)
        if vtt.CHAPTER in result:
            raise ValueError('输入为带中文章节标记的译文，请选择日语 VTT')
        return result
    if opt['mode']=='translate' or p.suffix.lower()=='.vtt':
        raise ValueError('此轨缺少日语 VTT，请选择转录并翻译')
    references=[r for r in job['tracks'] if r is not t and scripts[id(r)] and r.get('reference')] if script and opt['style']=='polish' and opt.get('fill') else []
    key=digest([fingerprint(p),script.name if script else None,opt['style'],opt.get('fill'),
                [(fingerprint(r['versions'][0]['path']),scripts[id(r)].name) for r in references]])
    path=cache/'ja'/key/'verified.vtt'
    if path.exists():
        result=path.read_text('utf-8-sig')
        vtt.parse(result)
        return result
    flags=['--postprocess','off']
    if script:
        flags=['--postprocess','script','--script',script]
        if opt['style']=='polish' and opt.get('fill'):
            if not references and not t.get('reference'):
                raise ValueError('补音需要至少一条同角色的其他参考轨，请指定参考或关闭补音')
        if references:
            bank=cache/'bank'/uuid.uuid4().hex
            report('建立补音参考库',0)
            for ref in references:
                ref_path=Path(ref['versions'][0]['path'])
                if matching_audio(ref_path,p):
                    raise ValueError('参考轨和目标录音重复')
                run_haas(bank/'log',opt['device'],['--build-bank',bank,'--script',scripts[id(ref)],ref_path],report)
            flags=['--postprocess','full','--script',script,'--bank',bank]
    work=path.parent/uuid.uuid4().hex
    report('转录中',0)
    info=run_haas(work,opt['device'],['--desktop-result',*flags,p],report)
    out=work/'result.vtt'
    if not out.exists():
        raise ValueError('未生成有效字幕，请检查静音或识别结果')
    result=out.read_text('utf-8-sig')
    vtt.parse(result)
    out.replace(path)
    v['report']=info
    return result

def publish(version,content,japanese):
    original=Path(version['base'])
    target=library.available(original,content,japanese)
    reused=target.exists()
    if not reused:
        write(target,content,overwrite=False)
    if target.read_bytes()!=content:
        raise ValueError('成品复读失败：'+target.name)
    version['target']=str(target)
    version['shortened']=library.shortened(original,target)
    return dict(path=str(target),reused=reused,sha=hashlib.sha256(content).hexdigest())

def process(job,cache,config,rules,notify,send=lambda event:None):
    options=job['options']
    japanese=options['mode']=='asr'
    tracks=job['tracks']
    job.update(error='',ready=0,outputs=[])
    scripts={}
    for t in tracks:
        t.update(progress=0,state='等待中',error='')
        needs_asr=options['mode']=='asr' or any(not v['source'] for v in t['versions'])
        scripts[id(t)]=script_for(t,cache) if needs_asr or (t.get('reference') and options['fill']) else None
    all_groups=[]
    errors=[]
    for i,t in enumerate(tracks):
        def report(stage,value):
            t.update(state=stage,progress=round(value*100))
            job.update(phase=f'{i+1}/{len(tracks)} · '+stage)
            notify()
        try:
            groups=[]
            for v in t['versions']:
                p=Path(v['path'])
                if not p.is_file():
                    raise ValueError('原音不存在：'+p.name)
                aligned=next((g for g in groups if not v['source'] and p.suffix.lower()!='.vtt'
                              and matching_audio(g['audio'],p)),None)
                if aligned is None:
                    text=make_ja(job,t,v,scripts,cache,report)
                    aligned=dict(text=text,audio=p,versions=[])
                    groups.append(aligned)
                aligned['versions'].append(v)
            all_groups.append(groups)
            job['ready']+=1
            report('日语已就绪',1)
        except Exception as ex:
            t.update(state='转录失败',error=str(ex)[:550])
            errors.append(t['title']+' · '+str(ex)[:550])
            notify()
    if errors:
        raise ValueError(' / '.join(errors)[:900])
    if not japanese:
        job['phase']='准备翻译'
        notify()
        api=Gateway(config)
        translate_tracks(job,all_groups,api,rules,cache,config,notify,send)
    for i,(t,groups) in enumerate(zip(tracks,all_groups)):
        report('写入成品',1)
        for g in groups:
            output=g['text'] if japanese else g['output']
            if not japanese:
                write(cache/'zh'/(digest([g['text'],output,i])+'.vtt'),output)
            data=render(output,options['format'])
            for version in g['versions']:
                job['outputs'].append(publish(version,data,japanese))
                notify()
        report('已交付',1)
    if len(job['outputs'])!=sum(len(t['versions']) for t in tracks):
        raise ValueError('交付清单不完整')
    for o in job['outputs']:
        if hashlib.sha256(Path(o['path']).read_bytes()).hexdigest()!=o['sha']:
            raise ValueError('成品已变更，请检查后重试')
    job.update(phase='交付完成',status='done',finished=time.time())


def chapter_source(track, group):
    if track['pick'] >= 0:
        title=track['scripts'][track['pick']].get('title','')
        if title:
            return title
    blocks,_=vtt.parse(group['text'])
    for block in blocks[1:]:
        note=re.fullmatch(r'NOTE[ \t]+(?:日文章节|タイトル|TITLE)[ \t]*[:：][ \t]*(.+)',
                          block.split('\n',1)[0],re.I)
        if note and (title:=library.chapter_title(note[1])):
            return title
    title=library.chapter_title(track['title'])
    if title:
        return title
    for version in group['versions']:
        if version['source'] and (title:=library.chapter_title(library.stem(Path(version['source'])))):
            return title
    return ''


def translate_tracks(job,groups,api,rules,cache,config,notify,send):
    """One conversation for this work. Reuse equal scripts, but always rebuild each timeline."""
    tracks=job['tracks']
    branches={}
    modes={}
    entries={}
    versions={}
    branch_ids={}
    for n,(track,edits) in enumerate(zip(tracks,groups),1):
        branches[n]=branch_ids.setdefault(track['branch'],len(branch_ids)+1)
        modes[n]=job['options']['style'] if track['pick']>=0 else 'noscript'
        title=chapter_source(track,edits[0])
        known={}
        for group in edits:
            lines=tuple(row['ja'] for row in vtt.rows(group['text']))
            version=known.setdefault(lines,len(known)+1)
            key=n,version
            if key not in entries:
                source={(n,0):title} if title and version==1 else {}
                source.update({(n,i):line for i,line in enumerate(lines,1)})
                entries[key]=source
                versions[key]=[]
            versions[key].append(group)

    session=translation.Conversation(api,rules,entries,modes,branches,cache,send)
    chapters={}
    def deliver(numbers,version):
        def progress(stage,value):
            for n in numbers:
                tracks[n-1].update(state=stage,progress=round(100*value))
            job['phase']='音轨 '+'、'.join(map(str,numbers))+' · '+stage
            notify()
        source={k:v for n in numbers for k,v in entries[n,version].items()}
        result=session.deliver(source,progress,version)
        for n in numbers:
            if (n,0) in result:
                chapters[n]=result[n,0]
            translated=[result[key] for key in entries[n,version] if key[1]]
            for group in versions[n,version]:
                group['output']=translation.build(group['text'],modes[n],translated,chapters.get(n))
        progress('已校验',1)

    size=config.get('joint',3)
    for version in sorted({v for _,v in entries}):
        numbers=[n for n,v in entries if v==version]
        for start in range(0,len(numbers),size):
            deliver(numbers[start:start+size],version)
