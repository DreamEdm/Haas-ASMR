import {useState,useEffect,useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {AudioLines,Layers,SlidersHorizontal,FolderOpen,FilePlus2,Files,Sun,Moon,ArrowUpRight,Check,ChevronRight,CircleAlert,Inbox,CheckCircle2,RefreshCw} from 'lucide-react'
import {GlassTabBar,GlassTabBarPanel} from '@/components/liquid-glass/glass-tab-bar'
import {GlassSurfaceProvider} from '@/components/liquid-glass/glass-surface'
import {GlassToaster} from '@/components/liquid-glass/glass-toast'
import {GlassActionButton,GlassButton,GlassTabs} from '@/components/liquid-glass'
import {GlassSelect} from '@/components/liquid-glass/glass-select'
import {Job,Track,options,nameOf,send,receive,call,native,busy,modes,status} from './bridge'
import LiveOutput,{showOutput,syncOutputs} from './LiveOutput'
import Preferences from './Preferences'
import wave from './Haas-wave.svg?inline'
import './style.css'

const nav=[{value:'studio',label:'工作台',icon:<AudioLines/>},{value:'queue',label:'任务队列',icon:<Layers/>},{value:'settings',label:'设置',icon:<SlidersHorizontal/>}]
const primary='bg-neutral-950 text-white dark:bg-neutral-100 dark:text-neutral-950'
const choose=(field:string)=>send('choose',{field})
function Brand(){return <div className="brand"><img className="haas-wave" src={wave} width="27" height="27" alt=""/>Haas<span>ASMR</span></div>}
function ImportActions(){return <div className="flex gap-3">
 <GlassButton icon={<FolderOpen/>} material="tinted" className={primary} onClick={()=>choose('folder')}>选择文件夹</GlassButton>
 <GlassButton icon={<FilePlus2/>} onClick={()=>choose('files')}>选择文件</GlassButton></div>}
function Empty(){
 return <div className="empty">
  <div className="landing">
   <div className="ripples" aria-hidden><span/><span/><span/><div><img className="haas-wave" src={wave} width="54" height="54" alt=""/></div></div>
   <h1>拖入音声，生成字幕</h1>
   <p>将作品文件夹、音频或日语 VTT 拖到此窗口</p>
   <ImportActions/>
  </div>
  <div className="legend">WAV　·　FLAC　·　MP3　·　M4A　·　OGG　·　VTT</div>
 </div>
}
type Selection={checked:Set<string>,toggle:(paths:string[],value:boolean)=>void}
function Mark({paths,label,selection}:{paths:string[],label:string,selection:Selection}){
 const count=paths.filter(p=>selection.checked.has(p)).length
 return <label className="mark" title={label}>
  <input type="checkbox" aria-label={label} checked={count===paths.length}
   ref={el=>{if(el)el.indeterminate=count>0&&count<paths.length}}
   onChange={e=>selection.toggle(paths,e.target.checked)}/>
 </label>
}
function Detail({j,t,i,selection}:{j:Job,t:Track,i:number,selection?:Selection}){
 const locked=busy(j)
 return <aside className="detail">
  <div className="spread"><small>音轨详情</small><small>{String(i+1).padStart(2,'0')} / {j.tracks.length}</small></div>
  <h2>{t.title}</h2>
  {t.branch&&<small>{t.branch}</small>}
  {j.status==='running'&&<div className="unit"><div className="spread">{t.state}<small>{t.progress}%</small></div><progress max="100" value={t.progress}/></div>}
  {t.error&&<div className="issue">{t.error}</div>}
  <div className="unit">
   <div className="spread"><strong>{t.pick===-2?'请选择对应台本':'台本匹配'}</strong>
    {!locked&&<GlassButton size="sm" onClick={()=>send('choose',{field:'script',id:j.id,track:i})}>指定台本</GlassButton>}</div>
   {t.scripts.map((s,k)=><button type="button" key={k} disabled={locked||s.invalid} className="candidate" aria-pressed={t.pick===k}
    onClick={()=>send('pick',{id:j.id,track:i,pick:k})}>
    <span className="rowline">{t.pick===k?<Check size={15}/>:<Files size={15}/>} {nameOf(s.path)} {s.chapter?' · 第 '+s.chapter+' 章':''}</span>
    <small>{s.path}</small><p>{s.hint}</p>
   </button>)}
   {(t.scripts.length>0||t.pick<0)&&<button className="candidate" disabled={locked} aria-pressed={t.pick===-1} onClick={()=>send('pick',{id:j.id,track:i,pick:-1})}>{t.pick===-1?'✓　':''}无台本</button>}
   {j.options.fill&&j.options.style==='polish'&&j.options.mode!=='translate'&&t.pick>=0&&<div className="rowline"><input type="checkbox" id="ref" disabled={locked} checked={!!t.reference} onChange={e=>send('reference',{id:j.id,track:i,checked:e.target.checked})}/><label htmlFor="ref">可供其他同角色轨道补音</label></div>}
  </div>
  <div className="unit"><strong>文件与输出 · {t.versions.length} 版</strong>
   {t.versions.map(v=><div key={v.path} className="version">
    <div className="versionPath">{selection&&t.versions.length>1&&<Mark selection={selection} paths={[v.path]} label={'选择版本 '+v.path}/>}<span>{v.path}</span></div>{v.source&&v.source!==v.path&&j.options.mode!=='asr'&&<small>已有日语字幕　{v.source}</small>}
    <small>{j.outputs.some(o=>o.path===v.target)?'已核验':'预计输出'}</small><div>{j.planError||v.target}</div>
    {!j.planError&&v.shortened&&<small>文件名超长，字幕名已缩短，播放器可能需要手动载入。</small>}
    {v.report&&<small>{v.report}</small>}
    {j.outputs.some(o=>o.path===v.target)&&<GlassButton size="sm" icon={<ArrowUpRight/>} onClick={()=>send('open',{path:v.target.slice(0,v.target.lastIndexOf('\\'))})}>打开所在文件夹</GlassButton>}
   </div>)}
  </div>
 </aside>
}
function Studio({j,i,select}:{j:Job,i:number,select:(i:number)=>void}){
 const o=j.options
 const edit=(changes:object)=>send('options',{id:j.id,changes})
 const track=j.tracks[i]??j.tracks[0]
 const locked=busy(j)
 const pending=j.tracks.filter(t=>t.pick===-2).length
 const paths=j.tracks.flatMap(t=>t.versions.map(v=>v.path))
 const [checked,setChecked]=useState(new Set<string>())
 const selection:Selection|undefined=j.status==='running'?undefined:{checked,toggle:(items,value)=>{
  setChecked(prev=>{
   const next=new Set(prev)
   for(const p of items)value?next.add(p):next.delete(p)
   return next
  })
 }}
 const detail=<Detail j={j} t={track} i={i} selection={selection}/>
 const matched=j.tracks.filter(t=>t.pick>=0).length
 const hasScript=matched>0
 const split=useRef<HTMLDivElement>(null)
 function reviewNext(){
  let next=j.tracks.findIndex((t,k)=>k>i&&t.pick===-2)
  if(next<0)next=j.tracks.findIndex(t=>t.pick===-2)
  if(next<0)return
  select(next)
  const row=split.current?.querySelectorAll<HTMLButtonElement>('button.tr')[next]
  row?.focus({preventScroll:true})
  row?.scrollIntoView({block:'center'})
  split.current?.querySelector('.detail')?.scrollTo(0,0)
 }
 return <div className="studio">
  <div className="spread title"><div className="grow truncate"><h1 title={j.home}>{j.title}</h1>
   <small>{j.tracks.length} 条音轨　·　{paths.length} 个文件　·　{j.status==='failed'?status.failed:j.phase}</small></div>
   <ImportActions/>
  </div>
  <div className="split" ref={split}>
   <div className="sheet">
    <div className="spread trackSummary">
    <div className="rowline">
     <strong>全部音轨</strong>
     <small aria-live="polite">台本已匹配 {matched}/{j.tracks.length}</small>
     {pending>0&&<button type="button" className="rowline" title="查看下一条待确认音轨" onClick={reviewNext}><CircleAlert size={15}/>{pending} 条待确认</button>}
    </div>
    {!locked?<GlassButton size="sm" icon={<FolderOpen/>} onClick={()=>send('choose',{field:'scriptFolder',id:j.id})}>打开字幕文件夹</GlassButton>:<small>{j.ready} / {j.tracks.length} 日语已就绪</small>}
    </div>
    <div className="trackRow">{selection&&<Mark selection={selection} paths={paths} label="全选音轨"/>}
     <div className="tr head"><span>#</span><span>名称</span><span>版本</span><span>台本</span><span>状态</span></div></div>
    {j.tracks.map((t,k)=><div className="trackRow" key={t.versions[0].path}>
     {selection&&<Mark selection={selection} paths={t.versions.map(v=>v.path)} label={'选择音轨 '+t.title+'（全部版本）'}/>}
     <button className="tr" aria-pressed={k===i} onClick={()=>select(k)}>
     <span>{String(k+1).padStart(2,'0')}</span><span className="truncate" title={t.title}>{t.title}</span>
     <span>{t.versions.length}</span><span>{t.pick===-2?'待确认':t.pick<0?'无台本':'已匹配'}</span>
     <span className="truncate" title={t.state}>{t.pick===-2?'待确认':t.state}</span>
    </button></div>)}
   </div>
   {['draft','waiting','queued'].includes(j.status)?detail:<LiveOutput id={j.id} running={j.status==='running'}>{detail}</LiveOutput>}
  </div>
  {j.error&&<div className="issue">{j.error}</div>}
  {!locked&&<div className="toolbar">
   <div className="flex flex-col gap-2"><span className="text-sm font-medium">处理方式</span>
    <GlassTabs aria-label="处理方式" size="lg" value={o.mode} onValueChange={v=>edit({mode:v})} options={options(modes)}/>
   </div>
   {o.mode!=='translate'&&<Select className="deviceSelect" label="设备" val={o.device} set={device=>edit({device})} values={{auto:'自动（推荐）',vulkan:'Vulkan',cpu:'CPU'}}/>}
   {hasScript&&<Select label="模式" val={o.style} set={style=>edit({style})} values={{restore:'还原',polish:'润色'}}/>}
   <Select label="格式" val={o.format} set={format=>edit({format})} values={{vtt:'VTT',lrc:'LRC',ass:'ASS'}}/>
   <Select className="saveSelect" label="保存" val={o.save} set={save=>edit({save})} values={{beside:'原音旁',mapped:'映射目录',custom:'自定义'}}/>
  </div>}
  <footer className="spread">
   {selection&&checked.size>0?<>
    <div className="grow" role="status">
     <strong className="block">已选 {checked.size} 个文件</strong>
     <small>仅从任务中移除，保留原文件和字幕</small>
    </div>
    <GlassButton size="lg" onClick={()=>setChecked(new Set())}>取消选择</GlassButton>
    <GlassButton size="lg" material="tinted" className={primary} onClick={()=>send('removeFiles',{id:j.id,paths:[...checked]})}>
     {checked.size===paths.length?'移除整部作品':j.status==='queued'?'撤回并移除所选':'移除所选'}
    </GlassButton>
   </>:<>
   <div className="grow"><small>{j.status==='done'?'已核验 '+j.outputs.length+' 份 · 复用 '+j.outputs.filter(x=>x.reused).length+' 份':j.planError?'输出设置':'所选音轨 · '+(j.outputs.length?'保存位置':'预计位置')}</small>
    <div className="truncate" title={track.versions[0].target}>{j.planError||track.versions[0].target}</div></div>
   {!locked&&hasScript&&o.style==='polish'&&o.mode!=='translate'&&<label className="rowline h-12"><input type="checkbox" checked={o.fill} onChange={e=>edit({fill:e.target.checked})}/>补音</label>}
   {!locked&&o.save==='custom'&&<GlassButton size="lg" icon={<FolderOpen/>} onClick={()=>choose('target')}>选目录</GlassButton>}
   {locked?<div className="rowline">{j.status==='done'?<CheckCircle2 size={18}/>:<Layers size={18}/>} {j.phase}</div>:
   <GlassActionButton key={j.id} material="tinted" className={primary} size="lg" pendingLabel="提交中" successLabel="已提交" errorLabel="重试" resetAfter={1400}
       onAction={()=>call('queue',{id:j.id})}>{pending?'暂挂待确认':j.status==='failed'?'重新入队':'加入队列'}</GlassActionButton>}
   </>}
  </footer>
 </div>
}
function Select({label,val,set,values,className=''}:{label:string,val:string,set:(v:string)=>void,values:Record<string,string>,className?:string}){
 return <GlassSelect className={className} label={label} value={val} options={options(values)} onValueChange={v=>{if(v)set(v)}}/>
}
function Queue({jobs,open}:{jobs:Job[],open:(j:Job)=>void}){
 return <div className="page">
  <div className="spread title"><div><h1>任务队列</h1><small>共 {jobs.length} 部作品　·　{jobs.filter(j=>j.status==='queued').length} 部等待处理</small></div><ImportActions/></div>
  {jobs.length===0&&<div className="blank"><Inbox size={32}/>暂无作品</div>}
  {jobs.map(j=><div className="job" key={j.id}>
    <div className="grow"><h3>{j.title}</h3><small>{j.tracks.length} 条音轨　·　{modes[j.options.mode as keyof typeof modes]}　·　{j.options.format.toUpperCase()}</small>
    {j.error&&<p className="issue">{j.error}</p>}{j.cleanupWarning&&<small>{j.cleanupWarning}</small>}</div>
    <div className="queueState"><strong>{status[j.status]}</strong>{j.status!=='failed'&&j.phase!==status[j.status]&&<small>{j.phase}</small>}</div>
    {j.status==='queued'&&<GlassButton onClick={()=>send('withdraw',{id:j.id})}>撤回</GlassButton>}
    {j.status!=='running'&&<GlassButton title="仅从列表移除，保留原文件和已生成的字幕" onClick={()=>send('dismiss',{id:j.id})}>移除</GlassButton>}
    <GlassButton icon={<ChevronRight/>} iconPosition="end" onClick={()=>open(j)}>{j.status==='failed'?'检查并重试':'查看'}</GlassButton></div>)}
 </div>
}
function App(){
 const [page,go]=useState('studio'),[jobs,setJobs]=useState<Job[]>([]),[id,setId]=useState('')
 const [config,setConfig]=useState<any>(),[chosen,choice]=useState<any>()
 const [dark,theme]=useState(localStorage.getItem('theme')==='dark')
 const [focused,setFocused]=useState<Record<string,string[]>>({})
 const [drag,dragging]=useState(false)
 const [scans,setScans]=useState(0)
 const active=useRef('')
 const job=jobs.find(j=>j.id===id)??jobs.at(-1)
 const index=job?Math.max(0,job.tracks.findIndex(t=>t.versions.some(v=>focused[job.id]?.includes(v.path)))):0
 const running=jobs.find(j=>j.status==='running')
 active.current=job?.id||''
 useEffect(()=>{
  document.documentElement.classList.toggle('dark',dark)
  localStorage.setItem('theme',dark?'dark':'light')
  native?.postMessage({cmd:'windowTheme',dark})
 },[dark])
 useEffect(()=>{
   const listener=({data:d}:any)=>{
    if(d.type==='preview'){showOutput(d);return}
    if(d.type==='scan'){
     setScans(n=>Math.max(0,n+d.delta))
    }else if(d.type==='state'){
     syncOutputs(d.jobs)
     setJobs(d.jobs)
     if(d.focus){setId(d.focus);go('studio')}
    }else if(d.type==='config')setConfig(d)
    else if(d.type==='chosen'){
     if(d.field==='target')send('options',{id:active.current,changes:{target:d.path}})
     else choice(d)
    }
    receive(d)
   }
   native?.addEventListener('message',listener)
   send('hello')
   return ()=>native?.removeEventListener('message',listener)
 },[])
 useEffect(()=>{
   window.ondragenter=e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();dragging(true)}}
   window.ondragover=e=>{e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect='copy'}
   window.ondragleave=e=>{if(!e.relatedTarget)dragging(false)}
   window.ondrop=e=>{
    e.preventDefault();dragging(false)
    const files=Array.from(e.dataTransfer?.files||[])
    if(files.length){
     try{native.postMessageWithAdditionalObjects({cmd:'drop'},files)}
     catch{receive({type:'error',message:'无法获取拖入路径，请使用选择文件或文件夹'})}
    }
   }
   window.ondragend=()=>dragging(false)
   return ()=>{window.ondragenter=window.ondragover=window.ondragleave=window.ondrop=window.ondragend=null}
 },[])
 return <GlassSurfaceProvider surface="liquid">
  <header><Brand/><div className="tools">
   {running&&<button className="run" title={running.title} onClick={()=>{setId(running.id);go('studio')}}><i/>{running.phase}</button>}
   <GlassButton className="w-10 !px-0" aria-label="切换主题" icon={dark?<Sun/>:<Moon/>} onClick={()=>theme(!dark)}/></div></header>
  <GlassTabBar className="mainNav" lens="liquid" items={nav} value={page} onValueChange={go} aria-label="主导航">
   <GlassTabBarPanel value="studio" className="section">{!job?<Empty/>:<Studio
    key={job.id+':'+job.tracks.reduce((sum,t)=>sum+t.versions.length,0)+':'+(job.status==='running')}
    j={job} i={index} select={n=>setFocused(x=>({...x,[job.id]:job.tracks[n].versions.map(v=>v.path)}))}/>}</GlassTabBarPanel>
   <GlassTabBarPanel value="queue" className="section"><Queue jobs={jobs} open={j=>{go('studio');setId(j.id)}}/></GlassTabBarPanel>
   <GlassTabBarPanel value="settings" className="section">{config&&<Preferences data={config} chosen={chosen}/>}</GlassTabBarPanel>
  </GlassTabBar>
  {drag&&<div className="dropzone"><FolderOpen size={44}/>松开以导入作品</div>}
  {scans>0&&!drag&&<div className="scanNotice" role="status"><RefreshCw className="motion-safe:animate-spin" size={16}/>正在识别音轨和台本…</div>}
  <GlassToaster className="appToaster"/>
 </GlassSurfaceProvider>
}
createRoot(document.getElementById('root')!).render(<App/>)
