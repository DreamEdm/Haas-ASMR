"""Newline JSON over private child-process pipes. One serial queue per Windows user."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from storage import Path
import shutil
import sys
import threading
import time
import re

import jobs
import library
import prepare_script
from ocr_models import MODELS, ModelStore
from gateway import Gateway,address,protect
from streaming import EFFORTS, migrate_effort
from storage import CATEGORIES,digest,read,rules,save,inside

DEFAULTS=dict(save='beside',target='',mode='both',style='restore',device='auto',format='vtt',fill=False)
INITIAL=dict(effort='medium',joint=3,stream=True,protocol='chat/completions',base='',secret='',model='',library='',mapped='',
             theme='light',retention=CATEGORIES,defaults=DEFAULTS,revision='default',
             pdfEngine=prepare_script.DEFAULT_PDF_ENGINE,pdfRepair=True,ocrModel='off')
lock=threading.RLock()
send_lock=threading.Lock()

def emit(**kwargs):
    with send_lock:
        print(json.dumps(kwargs,ensure_ascii=False),flush=True)

def init(profile):
    global folder,config,queue,rule_history,original,changed,ocr_store,reading_scripts
    folder=profile
    reading_scripts=set()
    ocr_store=ModelStore(folder/'ocr')
    folder.mkdir(exist_ok=True,parents=True)
    config={**deepcopy(INITIAL),**read(folder/'settings.json',{})}
    config.pop('review',None)
    # v1.0 stored GPU as cuda, and v1.1 also allowed explicit CUDA.
    if config['defaults'].get('device')=='cuda':
        config['defaults']['device']='auto'
    config.pop('devicePolicy',None)
    config['effort']=migrate_effort(config['effort'])
    original=rules()
    rule_history=read(folder/'versions.json',{})
    queue=read(folder/'jobs.json',[])
    changed=threading.Event()
    for job in queue:
        if job.get('options',{}).get('device')=='cuda':
            job['options']['device']='auto'
        if 'effort' in job.get('strategy',{}):
            job['strategy']['effort']=migrate_effort(job['strategy']['effort'])
        if job['status']=='running':
            job.update(status='failed',phase='任务已中断',error='可重新入队并恢复已完成的进度')
    if queue:
        save(folder/'jobs.json',queue)
        changed.set()

def public():
    return dict({k:v for k,v in config.items() if k!='secret'},hasKey=bool(config['secret']))

def config_info():
    emit(type='config',config=public(),saved=config.get('saved',0),rules=rule_history.get(config['revision'],original),
         versions=list(rule_history),original=original)

def status(focus=None):
    emit(type='state',jobs=[j for j in queue if not j.get('hidden')],focus=focus,busy=any(j['status']=='running' for j in queue))

def commit(focus=None):
    with lock:
        save(folder/'jobs.json',queue)
        status(focus)

def connection(msg):
    data=deepcopy(config)
    base=address(msg['base']) if msg.get('base') else ''
    if data['base']!=base:
        data['secret']=''
    data['base']=base
    data['protocol']=msg['protocol']
    if data['protocol'] not in ('messages','responses','chat/completions'):
        raise ValueError('不支持此协议')
    data['model']=msg.get('model','').strip()
    data['effort']=msg.get('effort',data['effort'])
    if data['effort'] not in EFFORTS:
        raise ValueError('请选择有效的思考等级')
    if msg.get('key'):
        key=msg['key'].strip()
        if not key.isascii() or not key.isprintable() or len(key)>4096:
            raise ValueError('密钥格式异常')
        data['secret']=protect(key)
    elif msg.get('clear'):
        data['secret']=''
    return data

def cleanup():
    for j in list(queue):
        if j['status']!='done' or not re.fullmatch('[a-f0-9]{32}',j['id']):
            continue
        base=folder/'cache'/j['id']
        if not inside(base,folder/'cache') or base.is_symlink() or base.is_junction():
            continue
        for key in CATEGORIES:
            days=config['retention'][key]
            target=base/key
            if days<0 or time.time()<j['finished']+days*86400 or not target.exists():
                continue
            if not inside(target,base) or target.is_symlink() or target.is_junction():
                continue
            try:
                # Only known per-job directories under the managed private cache.
                shutil.rmtree(target)
            except OSError:
                j['cleanupWarning']='缓存正在使用，下次重试'

def run_queue(once=False):
    while True:
        if not once:
            changed.wait(1800)
        changed.clear()
        with lock:
            cleanup()
        while True:
            with lock:
                job=next((j for j in queue if j['status']=='queued'),None)
                if job is None:
                    break
                job.update(status='running',phase='正在准备',error='')
                commit()
                data=deepcopy(config)
                current=rule_history.get(job.get('revision'),original)
                cache=folder/'cache'/job['id']
            try:
                if job['options']['mode']!='asr':
                    if job.get('endpoint')!=[data['base'],data['protocol'],data['model']]:
                        raise ValueError('模型设置已变化，请确认当前连接后重新入队')
                strategy=job.get('strategy',{})
                for field in ('effort','joint','stream'):
                    data[field]=strategy.get(field,data[field])
                jobs.process(job,cache,data,current,commit,lambda event:emit(type='preview',id=job['id'],**event))
            except Exception as ex:
                job.update(status='failed',phase='处理失败',error=str(ex)[:900] or type(ex).__name__)
                for track in job['tracks']:
                    if track['state'].startswith(('翻译','写入')):
                        track.update(state='处理失败',error=job['error'])
            with lock:
                commit()
                cleanup()
        if once:
            return

def preview(j):
    try:
        library.plan(j,config)
        for t in j['tracks']:
            for v in t['versions']:
                if inside(Path(v['base']),folder) or inside(Path(v['path']),folder/'cache'):
                    raise ValueError('请将原音和成品放在任务缓存目录之外')
        j['planError']=''
    except (OSError,ValueError) as ex:
        j['planError']=str(ex)
    if j['status']=='failed':
        j['phase']='处理失败'
    else:
        j['phase']='台本待确认' if any(t['pick']==-2 for t in j['tracks']) else '准备就绪'

def remove_items(job,paths=None):
    """Update the manifest under the queue lock. Paths identify existing inputs only."""
    if job['status']=='running':
        raise ValueError('作品正在处理，结束后可移除')
    index=queue.index(job)
    remaining=[]
    if paths is not None:
        if not isinstance(paths,list) or not paths or not all(isinstance(p,str) for p in paths):
            raise ValueError('请先勾选要移除的文件')
        selected=set(paths)
        inputs={v['path'] for t in job['tracks'] for v in t['versions']}
        if not selected.issubset(inputs):
            raise ValueError('音轨列表已变化，请重新选择')
        edited=deepcopy(job)
        for track in edited['tracks']:
            versions=[v for v in track['versions'] if v['path'] not in selected]
            if versions:
                remaining.append(dict(track,versions=versions))

    updated=queue.copy()
    if not remaining:
        if job['status']=='done' or (folder/'cache'/job['id']).is_dir():
            # Keep the retention schedule without retaining any input or output paths.
            updated[index]=dict(id=job['id'],status='done',hidden=True,
                                finished=job.get('finished',time.time()))
        else:
            updated.pop(index)
        message='已移除作品，保留原文件和字幕'
    else:
        edited['tracks']=remaining
        message=f'已移除 {len(selected)} 个文件，保留原文件和字幕'
        if job['status']=='done':
            targets={v['target'] for t in remaining for v in t['versions']}
            edited.update(outputs=[o for o in job['outputs'] if o['path'] in targets],ready=len(remaining))
        else:
            for track in remaining:
                track.update(state='准备就绪',progress=0,error='')
            pending=any(t['pick']==-2 for t in remaining)
            edited.update(status='waiting' if pending else 'draft',ready=0,error='',outputs=[])
            if not any(t.get('reference') and t['pick']>=0 for t in remaining) or sum(t['pick']>=0 for t in remaining)<2:
                edited['options']['fill']=False
            preview(edited)
            if job['status']=='queued':
                message=f'已移除 {len(selected)} 个文件，其余音轨请重新入队'
        updated[index]=edited
    save(folder/'jobs.json',updated)
    queue[:]=updated
    status()
    return dict(message=message)

def pdf_reader():
    settings=config
    return prepare_script.PdfReader(settings['pdfEngine'],settings['ocrModel'],ocr_store,
                                    repair=settings.get('pdfRepair',True),cache_dir=folder/'pdf-fonts')

def attach_script(msg):
    # OCR can take seconds per page. Keep the queue and UI responsive during import.
    with lock:
        job=next((j for j in queue if j['id']==msg.get('id') and not j.get('hidden')),None)
        if not job or job['status'] not in ('draft','failed','waiting'):
            raise ValueError('作品不存在或已提交')
        bulk=msg['cmd']=='scriptFolder'
        tracks=deepcopy(job['tracks'])
        if job['id'] in reading_scripts:
            raise ValueError('请等待当前台本读取完成')
        reading_scripts.add(job['id'])
    try:
        path=Path(msg['path'])
        snapshots=folder/'cache'/job['id']/'scripts'
        if bulk:
            if not msg['path'] or not path.is_dir():
                raise ValueError('请选择有效的台本文件夹')
            choices=library.match_script_folder(tracks,path,pdf_reader(),snapshots)
            if len(choices)!=len(tracks):
                raise ValueError('台本匹配结果与音轨数量不符')
        else:
            index=msg['track']
            extra=library.candidates(tracks[index],[path],Path(job['home']),True,
                                     reader=pdf_reader(),snapshots=snapshots)
            if not extra:
                raise ValueError('无法读取台本，请检查文件内容')
            if extra[0].get('invalid'):
                raise ValueError(extra[0]['hint'])
        with lock:
            if (not any(j is job for j in queue) or job.get('hidden')
                    or job['status'] not in ('draft','failed','waiting')):
                raise ValueError('作品已变更，请重新选择台本')
            # Merge into the latest options and reference flags, never the scan copy.
            edited=deepcopy(job)
            if bulk:
                count=matched=pending=missing=kept=0
                for track,items in zip(edited['tracks'],choices):
                    if track.get('scriptManual'):
                        kept+=1
                    elif not items:
                        missing+=1
                    else:
                        count+=len(items)
                        library.attach(track,items)
                        if track['pick']==-2:
                            pending+=1
                        else:
                            matched+=1
                message=f'候选 {count} 个，匹配 {matched} 轨，待确认 {pending} 轨，未匹配 {missing} 轨（保留原选择）'
                if kept:
                    message+=f'，保留手选 {kept} 轨'
                if not count:
                    return dict(message=message)
                waiting=any(t['pick']==-2 for t in edited['tracks'])
                edited.update(status='waiting' if waiting else 'draft',error='')
            else:
                track=edited['tracks'][index]
                library.attach(track,extra)
                track['scriptManual']=track['pick']>=0
                if edited['status']=='waiting' and all(t['pick']!=-2 for t in edited['tracks']):
                    edited['status']='draft'
            preview(edited)
            save(folder/'jobs.json',[edited if j is job else j for j in queue])
            job.update(edited)
            status()
            if bulk:
                return dict(message=message)
    finally:
        with lock:
            reading_scripts.discard(job['id'])

def refresh_job(job):
    preview(job)
    if job['status']=='waiting' and not any(t['pick']==-2 for t in job['tracks']):
        job['status']='draft'
    commit()

def handle(msg):
    global config,queue
    cmd=msg['cmd']
    if cmd=='ocrStatus':
        return ocr_store.status()
    if cmd in ('ocrDownload','ocrRemove'):
        model=msg['model']
        if model not in MODELS:
            raise ValueError('请选择有效的 OCR 模型')
        if cmd=='ocrDownload':
            ocr_store.download(model)
            return dict(message='OCR 模型下载完成',**ocr_store.status())
        with lock:
            if config['ocrModel']==model:
                raise ValueError('请先切换或关闭 OCR 并保存设置')
            ocr_store.remove(model)
        return dict(message='OCR 模型已删除',**ocr_store.status())
    if cmd in ('script','scriptFolder'):
        return attach_script(msg)
    if cmd=='scan':
        paths=msg['paths']
        groups=[[p] for p in paths if Path(p).is_dir()]
        files=[p for p in paths if not Path(p).is_dir()]
        if files:
            groups.append(files)
        errors=[]
        for group in groups:
            try:
                j=library.discover(group,config['defaults'],pdf_reader(),folder/'cache')
                with lock:
                    preview(j)
                    queue.append(j)
                    commit(j['id'])
            except Exception as ex:
                errors.append(str(ex))
        if errors:
            raise ValueError(' / '.join(errors)[:500])
        return
    if cmd in ('models','test'):
        api=Gateway(connection(msg))
        if cmd=='models':
            return dict(models=api.models())
        api.ask('Reply with OK.')
        return dict(message='连接成功')
    with lock:
        if cmd=='hello':
            config_info()
            status()
            return
        if cmd=='settings':
            change=connection(msg)
            for field in ('library','mapped','theme','pdfEngine','ocrModel'):
                change[field]=msg.get(field,config[field])
            if change['pdfEngine'] not in prepare_script.PDF_ENGINES:
                raise ValueError('请选择有效的 PDF 解析库')
            model=change['ocrModel']
            if model!='off' and (model not in MODELS or not ocr_store.ready(model)):
                raise ValueError('请先下载所选 OCR 模型')
            if msg.get('joint',config['joint']) not in (1,2,3):
                raise ValueError('翻译策略无效')
            for field in ('joint','stream','pdfRepair'):
                change[field]=msg.get(field,config[field])
            if not isinstance(change['pdfRepair'],bool):
                raise ValueError('PDF 智能修复开关无效')
            retention={k:int(msg['retention'][k]) for k in CATEGORIES}
            if any(n < -1 or n>36500 for n in retention.values()):
                raise ValueError('保留天数须在 -1 到 36500 之间')
            change['retention']=retention
            change['saved']=time.time_ns()//1000000
            save(folder/'settings.json',change)
            config=change
            for job in queue:
                if job['status'] in ('draft','failed','waiting'):
                    preview(job)
            config_info()
            commit()
            changed.set()
            return dict(message='设置已保存')
        if cmd=='rules':
            if 'rules' in msg:
                items=msg['rules']
                if set(items)!=set(original) or not all(isinstance(s,str) and 0<len(s.strip())<=120000 for s in items.values()):
                    raise ValueError('规则不能为空，单份最多 120000 字符')
                rev=time.strftime('%Y-%m-%d %H:%M:%S')+' · '+digest(items)[:6]
                rule_history[rev]=items
                save(folder/'versions.json',rule_history)
            else:
                rev=msg['revision']
                if rev!='default' and rev not in rule_history:
                    raise ValueError('版本不存在')
            config['revision']=rev
            save(folder/'settings.json',config)
            config_info()
            return dict(message='翻译规则已更新')
        j=next((j for j in queue if j['id']==msg.get('id') and not j.get('hidden')),None)
        if not j:
            raise ValueError('作品不存在')
        if j['id'] in reading_scripts and cmd in ('dismiss','removeFiles','queue','pick'):
            raise ValueError('请等待当前台本读取完成')
        if cmd=='withdraw' and j['status']=='queued':
            j.update(status='draft',phase='已退回')
            commit()
            return
        if cmd=='dismiss':
            return remove_items(j)
        if cmd=='removeFiles':
            return remove_items(j,msg.get('paths') or [])
        if j['status'] not in ('draft','failed','waiting'):
            raise ValueError('当前任务已提交')
        if cmd=='options':
            for k,v in msg['changes'].items():
                if k in DEFAULTS:
                    j['options'][k]=v
        elif cmd in ('pick','reference'):
            t=j['tracks'][msg['track']]
            if cmd=='pick':
                pick=int(msg['pick'])
                if pick < -1 or pick>=len(t['scripts']) or pick>=0 and t['scripts'][pick].get('invalid'):
                    raise ValueError('请选择可用台本')
                t['pick']=pick
                t['scriptManual']=True
            if cmd=='reference':
                t['reference']=bool(msg['checked'])
        elif cmd=='queue':
            preview(j)
            if j['planError']:
                raise ValueError(j['planError'])
            if j['options']['fill'] and j['options']['style']=='polish' and j['options']['mode']!='translate':
                scripts=[t for t in j['tracks'] if t['pick']>=0]
                refs=[t for t in scripts if t.get('reference')]
                if scripts and (len(scripts)<2 or not refs):
                    raise ValueError('补音请先选中其他同角色音轨，在详情里勾选参考轨，或关闭补音')
            if any(t['pick']==-2 for t in j['tracks']):
                j.update(status='waiting',phase='台本待确认')
                commit()
                return dict(message='作品暂挂，等待台本确认')
            if j['options']['mode']!='asr' and not (config['model'] and config['base']):
                raise ValueError('请在设置中保存接口地址和模型，或选择仅转录')
            j.setdefault('revision',config['revision'])
            j['strategy']={k:config[k] for k in ('effort','joint','stream')}
            j['endpoint']=[config['base'],config['protocol'],config['model']]
            config['defaults']={**j['options'],'mode':'both' if j['options']['mode']=='translate' else j['options']['mode']}
            save(folder/'settings.json',config)
            j.update(status='queued',phase='等待处理',error='')
            queue.remove(j)
            queue.append(j)
            commit()
            changed.set()
            return dict(message='已加入队列')
        else:
            raise ValueError('不支持的操作')
        refresh_job(j)

def dispatch(msg):
    try:
        if msg['cmd'] in ('script','scriptFolder'):
            emit(type='scan',delta=1)
        result=handle(msg) or {}
        emit(type='reply',seq=msg.get('seq'),**result)
    except Exception as ex:
        emit(type='error',seq=msg.get('seq'),message=str(ex)[:600] or type(ex).__name__)
    finally:
        if msg.get('cmd') in ('scan','script','scriptFolder'):
            emit(type='scan',delta=-1)

if __name__=='__main__':
    # The host treats every stdout line as a JSON message.
    os.environ['PYMUPDF_MESSAGE']='logging:'
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stdin.reconfigure(encoding='utf-8-sig')
    init(Path(sys.argv[1]))
    threading.Thread(target=run_queue,daemon=True).start()
    pool=ThreadPoolExecutor(max_workers=2)
    for line in sys.stdin:
        msg=json.loads(line)
        if msg['cmd'] in ('scan','script','scriptFolder','models','test','ocrDownload'):
            pool.submit(dispatch,msg)
        else:
            dispatch(msg)
    os._exit(0)
