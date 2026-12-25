import {useEffect,useLayoutEffect,useRef,useState,useSyncExternalStore} from 'react'
import {GlassButton, GlassTabs} from '@/components/liquid-glass'
import {ArrowDown, ChevronRight} from 'lucide-react'
import {options} from './bridge'

type Preview={id:string,request:string,state:'waiting'|'connected'|'buffered'|'cached'|'interrupted',
 stage:string,raw:string,total:number,count:number,seconds:number,done:boolean,
 rows:{ref:string,ja:string,zh:string}[]}
type Snapshot={current:Preview,started:number,body?:Preview}
// Retain one recent translation per visible job, never the full output history.
const snapshots=new Map<string,Snapshot>()
const callbacks=new Set<()=>void>()
const subscribe=(cb:()=>void)=>{callbacks.add(cb);return ()=>{callbacks.delete(cb)}}
export function showOutput(value:Preview){
 const last=snapshots.get(value.id)
 const started=last&&last.current.request===value.request?last.started:performance.now()-value.seconds*1000
 const body=value.stage==='翻译'&&value.done&&value.raw&&value.state!=='interrupted'?value:last?.body
 snapshots.set(value.id,{current:value,started,body})
 callbacks.forEach(fn=>fn())
}
export function syncOutputs(jobs:{id:string,status:string,phase:string}[]){
 const keep=new Set(jobs.filter(j=>['done','failed','running'].includes(j.status)&&j.phase!=='正在准备').map(j=>j.id))
 let changed=false
 for(const id of snapshots.keys())if(!keep.has(id)){snapshots.delete(id);changed=true}
 if(changed)callbacks.forEach(fn=>fn())
}

function Elapsed({snapshot,running}:{snapshot:Snapshot,running:boolean}){
 const {current,started}=snapshot
 const active=running&&!current.done
 const [,tick]=useState(0)
 useEffect(()=>{
  if(!active)return
  const timer=window.setInterval(()=>tick(n=>n+1),1000)
  return ()=>window.clearInterval(timer)
 },[active,started])
 if(current.state==='cached')return <>本地缓存</>
 return <>{active?Math.max(current.seconds,Math.floor((performance.now()-started)/1000)):current.seconds} 秒</>
}

export default function LiveOutput({id,children,running}:{id:string,children:React.ReactNode,running:boolean}){
 const snapshot=useSyncExternalStore(subscribe,()=>snapshots.get(id))
 const data=snapshot?.current
 const [detail,toggle]=useState(false)
 const [mode,change]=useState('pair')
 const [paused,hold]=useState<Preview>()
 const box=useRef<HTMLDivElement>(null)
 const frozen=paused&&paused.request===data?.request&&!data.done&&running?paused:undefined
 const previous=!data?.raw?snapshot?.body:undefined
 const view=frozen||previous||data
 useLayoutEffect(()=>{
  if(!frozen&&box.current)box.current.scrollTop=box.current.scrollHeight
 },[view,frozen,mode,detail,data?.request])
 if(!snapshot||!data||!view)return <>{children}</>
 if(detail)return <div className="liveDetails">
   <GlassButton size="sm" onClick={()=>toggle(false)}>返回实时输出</GlassButton>{children}
 </div>
 const raw=mode==='raw'||!view.total
 const waiting=data.state==='interrupted'||!running?'本次请求已结束，未收到正文':
  data.state==='buffered'?'接口使用非流式返回，等待完整正文…':
  data.state==='connected'?'已连接，等待模型返回正文…':'已发出请求，等待接口响应…'
 return <aside className="detail live">
  <div className="spread">
   <strong>{data.stage} · {running&&!data.done?'实时输出':'输出预览'}</strong>
   <GlassButton size="sm" icon={<ChevronRight/>} iconPosition="end" onClick={()=>toggle(true)}>轨道详情</GlassButton>
  </div>
  <div className="spread wrap">
   {view.total>0&&<GlassTabs aria-label="预览内容" options={options({pair:'双语',raw:'原始输出'})} value={mode} onValueChange={change}/>}
   <small>{data.total>0?(data.count+' / '+data.total+' 条')+' · ':''}<Elapsed snapshot={snapshot} running={running}/></small>
  </div>
  {data.stage==='翻译'&&<progress max={data.total} value={data.count}/>}
  {!data.raw&&<small role="status">{waiting}{previous&&<><br/>下方保留上一批译文</>}</small>}
  <div className="liveScroll" ref={box} onScroll={e=>{
    const el=e.currentTarget
    if(el.scrollHeight-el.clientHeight-el.scrollTop>12){
     if(!frozen&&!previous&&running&&!data.done&&data.raw)hold(data)
    }else if(frozen)hold(undefined)
  }}>
   {!view.raw?null:raw||!view.rows.length?
    <pre>{view.raw}</pre>:view.rows.map((r,i)=><div className="liveLine" key={r.ref+i}>
     <small>{r.ref}</small><p>{r.ja}</p><div>{r.zh}</div>
    </div>)}
  </div>
  {frozen?<GlassButton size="sm" icon={<ArrowDown/>} onClick={()=>hold(undefined)}>回到实时输出</GlassButton>:
   <small>预览最近输出，成品沿用原字幕时间轴</small>}
 </aside>
}
