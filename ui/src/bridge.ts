import {toast} from '@/components/liquid-glass/glass-toast'
export type Track={title:string,branch:string,versions:{path:string,source:string,target:string,report?:string,shortened?:boolean}[],
 scripts:{path:string,hint:string,chapter?:number,invalid?:boolean,pdfHints?:Record<string,string[]>}[],pick:number,state:string,progress:number,error?:string,reference?:boolean}
export type Job={id:string,title:string,home:string,tracks:Track[],status:string,phase:string,error:string,planError?:string,
  options:{mode:string,save:string,format:string,device:string,style:string,target:string,fill:boolean},
  outputs:{path:string,reused:boolean}[],ready:number,cleanupWarning?:string}
export type Config={effort:string,joint:number,stream:boolean,base:string,protocol:string,model:string,hasKey:boolean,theme:string,revision:string,library:string,mapped:string,retention:Record<string,number>,pdfEngine:string,pdfRepair:boolean,ocrModel:string}
export type Rules=Record<string,string>
export const native=(window as any).chrome?.webview
let counter=0
const waiting=new Map<number,{resolve:(v:any)=>void,reject:(e:Error)=>void}>()
export function send(cmd:string,args:object={}){native?.postMessage({cmd,...args})}
export function call(cmd:string,args:object={}):Promise<any>{
 return new Promise((resolve,reject)=>{
   const seq=++counter
   waiting.set(seq,{resolve,reject})
   send(cmd,{...args,seq})
 })
}
export function receive(data:any){
 const ticket=waiting.get(data.seq)
 if(ticket)waiting.delete(data.seq)
 if(data.type==='error'){
   toast.error(data.message)
   ticket?.reject(new Error(data.message))
 }else{
   if(data.message)toast.success(data.message)
   ticket?.resolve(data)
 }
}
export const nameOf=(p:string)=>p.split(/[\\/]/).pop()||p
export const options=(o:Record<string,string>)=>Object.entries(o).map(([value,label])=>({value,label}))
export const modes={both:'转录并翻译',asr:'仅转录',translate:'仅翻译'}
export const busy=(j:Job)=>['queued','running','done'].includes(j.status)
export const status:Record<string,string>={draft:'待提交',queued:'排队中',waiting:'待确认',running:'处理中',failed:'处理失败',done:'已完成'}
