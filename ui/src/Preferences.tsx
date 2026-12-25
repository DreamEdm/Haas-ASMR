import {useState,useEffect} from 'react'
import {GlassButton,GlassTabs} from '@/components/liquid-glass'
import {GlassInput} from '@/components/liquid-glass/glass-input'
import {GlassSelect} from '@/components/liquid-glass/glass-select'
import {FolderOpen,RefreshCw,Upload,Check,ChevronRight,Download,Trash2} from 'lucide-react'
import {Field,FieldLabel} from '@ui-sdk/react/field'
import {send,call,options,Config,Rules} from './bridge'

const sections={api:'模型连接',rules:'翻译规则',paths:'目录映射',cache:'缓存管理',script:'台文转录'}
const pdfEngines={pypdf:'pypdf',pymupdf:'PyMuPDF',pdfplumber:'pdfplumber'}
const ocrNames={ndl:'NDLOCR-Lite',manga:'Manga OCR'}
type OcrStatus={
 models:Record<string,{ready:boolean,partial:boolean,missing:number}>
 progress:{model:string,done:number,total:number}|null
}

function ScriptPreferences({value,saved,change}:{value:Config,saved:string,change:(part:Partial<Config>)=>void}){
 const [status,setStatus]=useState<OcrStatus>()
 const [pending,setPending]=useState('')
 const [confirm,setConfirm]=useState('')
 const downloading=status?.progress?.model
 const busy=!!pending||!!downloading
 useEffect(()=>{
   let active=true
   let timer:number
   const refresh=async()=>{
     try{
       const result:OcrStatus=await call('ocrStatus')
       if(!active)return
       setStatus(result)
       if(result.progress||pending)timer=window.setTimeout(refresh,600)
     }catch{/* bridge displays the error */}
   }
   void refresh()
   return ()=>{active=false;window.clearTimeout(timer)}
 },[pending])
 const manage=async(model:string,remove=false)=>{
   setConfirm('')
   setPending(model)
   try{
     const result=await call(remove?'ocrRemove':'ocrDownload',{model})
     setStatus(result)
     if(remove&&value.ocrModel===model)change({ocrModel:'off'})
   }catch{/* bridge displays the error */}
   finally{setPending('')}
 }
 const choices=options(ocrNames).map(item=>({...item,disabled:!status?.models[item.value].ready}))
 return <>
  <div className="strategy">
   <GlassSelect label="PDF 解析库" className="w-full" options={options(pdfEngines)} value={value.pdfEngine}
    onValueChange={pdfEngine=>pdfEngine&&change({pdfEngine})}/>
   <GlassSelect label="OCR 模型" className="w-full" options={[{value:'off',label:'关闭'},...choices]}
    value={value.ocrModel} onValueChange={ocrModel=>ocrModel&&change({ocrModel})}/>
  </div>
  <div className="pdf-repair">
   <label className="rowline"><input type="checkbox" checked={value.pdfRepair??true}
    onChange={e=>change({pdfRepair:e.target.checked})}/>智能修复 PDF 文字编码</label>
   <small>自动恢复竖排文字、缺失字符及异常字体映射，保留原文标点和特殊符号。</small>
  </div>
  <div className="ocr-models">
   <h3>下载 OCR 模型</h3>
   <small>下载后可在上方选择模型，离线使用。保存后请重新选择 PDF。</small>
   {Object.entries(ocrNames).map(([key,label])=>{
     const info=status?.models[key]
     const progress=downloading===key?status?.progress:null
     const percent=progress?.total?Math.floor(100*progress.done/progress.total):0
     const selected=saved===key
     return <div key={key} className="spread wrap ocr-item">
      <div><strong>{label}</strong> <small>{key==='manga'?'ONNX · INT8':'ONNX'}</small>
       <p role="status">{progress?'下载中 '+percent+'%':!info?'正在检查…':info.ready?
        (selected?'使用中，切换并保存后可删除':'已下载'):('需下载 '+(info.missing/1048576).toFixed(1)+' MiB')}</p>
       {progress&&<progress aria-label={label+' 下载进度'} max={100} value={percent}/>}
      </div>
      <div className="rowline">
       {confirm===key?<><GlassButton onClick={()=>setConfirm('')}>取消</GlassButton>
        <GlassButton disabled={busy} onClick={()=>manage(key,true)}>确认删除</GlassButton></>:<>
        {info?.partial&&!selected&&<GlassButton disabled={busy} icon={<Trash2/>} onClick={()=>setConfirm(key)}>删除</GlassButton>}
        {!info?.ready&&<GlassButton disabled={!info||busy} icon={<Download/>} onClick={()=>manage(key)}>
         {progress?'下载中':info?.partial?'继续下载':'下载'}</GlassButton>}
       </>}
      </div>
     </div>
   })}
  </div>
 </>
}
const levels={low:'低',medium:'中',high:'高'}
const protocols={'chat/completions':'Chat Completions',responses:'Responses',messages:'Anthropic Messages'}
const types:Record<string,string>={ja:'日语 VTT 与转录记录',zh:'中文 VTT 工作稿',summary:'作品摘要',batches:'翻译批次',scripts:'台本清洗副本',bank:'补音参考库',audio:'临时音频副本'}
const names:Record<string,string>={noscript:'无台本',restore:'还原',polish:'润色'}
const button='bg-neutral-950 text-white dark:bg-neutral-100 dark:text-neutral-950'
function Input({label,value,set,secret=false,hint=''}:{label:string,value:string,set:(s:string)=>void,secret?:boolean,hint?:string}){
 return <Field className="field"><FieldLabel>{label}</FieldLabel>
 <GlassInput className="w-full" type={secret?'password':'text'} autoComplete="off" size="lg" value={value}
  clearLabel="清空" onValueChange={set} placeholder={hint}/></Field>
}
type Props={data:{config:Config,rules:Rules,versions:string[],original:Rules,saved:number},chosen?:{field:string,path:string,text:string}}
export default function Preferences({data,chosen}:Props){
 const [tab,section]=useState('api')
 const tabIndex=Object.keys(sections).indexOf(tab)
 const [c,update]=useState(data.config),[key,setKey]=useState(''),[clear,erase]=useState(false)
 const [models,list]=useState<string[]>([])
 const [files,edit]=useState(data.rules),[file,select]=useState('restore/translation.md')
 const [incoming,preview]=useState('')
 const [selected,version]=useState(data.config.revision)
 const change=(part:Partial<Config>)=>update(prev=>({...prev,...part}))
 useEffect(()=>{update(data.config);erase(false);setKey('')},[data.saved])
 useEffect(()=>{edit(data.rules);version(data.config.revision);preview('')},[data.config.revision])
 useEffect(()=>{
  if(!chosen)return
  if(chosen.field==='rule')preview(chosen.text)
  else change({[chosen.field]:chosen.path})
 },[chosen])
 const request=()=>({...c,key,clear})
 const getModels=async()=>{
   try{
    const response=await call('models',request())
    list(response.models)
    if(!c.model&&response.models.length===1)change({model:response.models[0]})
   }catch{list([])}
 }
 const templates=Object.keys(files).map(value=>{const [mode,part]=value.split('/')
   return {value,label:part?names[mode]+' · '+(part==='prompt.md'?'翻译提示词':'翻译规范'):'长作品备用摘要'}})
 return <div className="prefs">
  <nav><h1>设置</h1><div className="prefsNav">
   <span className="prefsIndicator" aria-hidden="true" style={{transform:`translate3d(0,${tabIndex*53}px,0)`}}/>
   {Object.entries(sections).map(([v,label])=>
    <button key={v} aria-pressed={tab===v} onClick={()=>section(v)}>{label}<ChevronRight size={16}/></button>)}
  </div></nav>
  <div className="form" key={tab}>
  <h2>{sections[tab as keyof typeof sections]}</h2>
  {tab==='script'&&<ScriptPreferences value={c} saved={data.config.ocrModel} change={change}/>}
  {tab==='api'&&<>
   <GlassTabs options={options(protocols)} value={c.protocol} onValueChange={protocol=>{change({protocol});list([])}} aria-label="接口协议"/>
   <Input label="Base URL" value={c.base} hint="https://example.com/v1" set={base=>{change({base});list([]);setKey('')}}/>
   <Input label="API Key" secret value={key} set={v=>{setKey(v);erase(false);list([])}} hint={!clear&&data.config.hasKey&&data.config.base===c.base?'已加密保存 · 留空沿用密钥':'填写密钥，本机免认证服务可留空'}/>
   <div className="spread"><small>使用 Windows 当前用户加密保存</small>
    {data.config.hasKey&&<button className="mutelink" onClick={()=>{erase(!clear);setKey('')}}>{clear?'撤销移除':'保存时移除旧密钥'}</button>}</div>
   <div className="rowline wrap model-picker-row">
    <div className="model-picker-action">
     <GlassButton size="lg" onClick={getModels} icon={<RefreshCw/>}>获取模型</GlassButton>
    </div>
    {models.length>0&&<GlassSelect label="选择模型" className="w-[305px]" options={models.map(value=>({label:value,value}))} search="搜索模型 ID" placeholder={'共 '+models.length+' 个模型'} value={c.model||null} onValueChange={model=>model&&change({model})}/>}
   </div>
   <Input label="模型 ID" value={c.model} hint="从列表选择，或直接填写" set={model=>change({model})}/>
   <div className="strategy">
    <GlassSelect label="思考等级" className="w-full" value={c.effort} options={options(levels)} onValueChange={effort=>effort&&change({effort})}/>
    <GlassSelect label="每轮交付" className="w-full" value={String(c.joint)} options={options({'1':'单轨','2':'最多两轨','3':'最多三轨'})} onValueChange={v=>v&&change({joint:Number(v)})}/>
   </div>
   <label className="rowline"><input type="checkbox" checked={c.stream} onChange={e=>change({stream:e.target.checked})}/>流式输出</label>
   <small>同一作品共享全文和前轮译文，分批交付标题与正文。超出上下文时自动缩短历史或改用摘要。</small>
   <small>仅向此地址发送翻译规则、章节标题、字幕和相关上下文。原音留在本机。测试连接发送一条固定短文本。</small>
  </>}
  {tab==='rules'&&<>
   <div className="rowline wrap"><GlassSelect label="规则版本" className="w-[290px]" value={selected} onValueChange={v=>v&&version(v)}
    options={[{value:'default',label:'出厂默认'},...data.versions.map(value=>({value,label:value})).reverse()]}/>
   <GlassButton disabled={selected===data.config.revision} onClick={()=>send('rules',{revision:selected})}>切换版本</GlassButton></div>
   <div className="rowline wrap"><GlassSelect label="规则文件" value={file} options={templates} onValueChange={v=>{if(v){select(v);preview('')}}}/>
    <GlassButton icon={<Upload/>} onClick={()=>send('choose',{field:'rule'})}>导入 Markdown</GlassButton></div>
   <textarea className="rule" spellCheck={false} value={files[file]} aria-label="当前规则" onChange={e=>edit({...files,[file]:e.target.value})}/>
   {incoming&&<><strong>导入预览 · 将替换当前规则</strong><textarea className="rule" readOnly value={incoming}/>
    <div className="rowline"><GlassButton onClick={()=>preview('')}>取消</GlassButton>
    <GlassButton onClick={()=>{edit({...files,[file]:incoming});preview('')}}>采用导入内容</GlassButton></div></>}
   <div className="spread"><GlassButton onClick={()=>edit({...files,[file]:data.original[file]})}>恢复本项默认</GlassButton>
    <GlassButton className={button} material="tinted" icon={<Check/>} onClick={()=>send('rules',{rules:files})}>保存为新版本</GlassButton></div>
   <small>已入队的作品沿用原版本。只导入文字规则，程序负责时间轴和文件交付。</small>
  </>}
  {tab==='paths'&&<>
   <p>将音声库内的相对路径沿用到字幕库。单轨和整部作品使用同一套映射。</p>
   {(['library','mapped'] as const).map(field=><div className="pathinput" key={field}>
    <Input label={field==='library'?'音声库根目录':'字幕库根目录'} value={c[field]} set={value=>change({[field]:value})}/>
    <GlassButton size="lg" icon={<FolderOpen/>} onClick={()=>send('choose',{field})}>选择</GlassButton>
   </div>)}
   <small>在工作台将保存方式设为“映射目录”后生效。</small>
  </>}
  {tab==='cache'&&<>
   <p>从成功交付起算。填 -1 长期保留，0 立即清理，正数为保留天数。失败任务保留恢复数据。</p>
   {Object.entries(c.retention).map(([k,n])=><label key={k} className="spread days"><span>{types[k]}</span>
    <span><input aria-label={types[k]} type="number" min="-1" max="36500" value={n} onChange={e=>change({retention:{...c.retention,[k]:Number(e.target.value)}})}/> 天</span></label>)}
   <small>保存后对所有已完成作品应用清理策略，原件和结果文件始终保留。</small>
  </>}
  {tab!=='rules'&&<div className="rowline save">
   {tab==='api'&&<GlassButton disabled={!c.model||!c.base} onClick={()=>call('test',request()).catch(()=>{})}>测试连接</GlassButton>}
   <GlassButton material="tinted" className={button} icon={<Check/>} onClick={()=>send('settings',request())}>保存设置</GlassButton>
  </div>}
  </div>
 </div>
}
