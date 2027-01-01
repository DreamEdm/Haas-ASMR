using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading.Tasks;
using System.Text.RegularExpressions;
using System.Globalization;
using System.Web.Script.Serialization;
using System.Security.Cryptography;
class Haas {
 static string root=Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"..")),device="vulkan",track="",temp;
 static bool central,debug,drop,automatic=true,check,verified;
 [System.Runtime.InteropServices.DllImport("kernel32.dll")]
 static extern uint SetErrorMode(uint mode);
 static void StopWorker(){
 var p=worker;worker=null;
 if(p==null)return;
 try{p.StandardInput.Close();if(!p.WaitForExit(2000))Kill(p);p.WaitForExit();}catch{Kill(p);}finally{p.Dispose();}
 }
 static readonly string[] Backends={"vulkan","cpu"};
 static void EnvironmentCheck(){
 Say("Windows x64 / CLR "+Environment.Version+" / "+root);
 var release=Microsoft.Win32.Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full","Release",0);
 if(Convert.ToInt32(release)<528040)throw new Exception("需要 .NET Framework 4.8 或更高版本");
 Say("[通过] .NET Framework 4.8+、配置和日志写入");
 foreach(var tool in new[]{"ffmpeg","ffprobe"})Say("[通过] "+Run(tool,"-version").Split('\n')[0].Trim());
 string pcm=Path.Combine(Path.GetTempPath(),"haas-check-"+Guid.NewGuid()+".pcm");
 try{
 Run("ffmpeg","-nostdin -v error -f lavfi -i sine=frequency=440:sample_rate=16000:duration=2 -f s16le "+Q(pcm));
 VerifyModel();
 Say("[通过] 模型 SHA-256");
 string preferred=null;
 foreach(var backend in Backends){
 device=backend;
 try{
 Load();
 using(var fs=File.OpenRead(pcm))Infer(fs,0,"check");
 if(preferred==null)preferred=backend;
 Say("[通过] "+backend+" 实际推理");
 }catch(Exception e)when(!cancel){Say("[不可用] "+backend+" "+e.Message);}
 finally{StopWorker();}
 }
 if(preferred==null)throw new Exception("没有可用后端，请检查 CPU 指令集、运行库及驱动");
 Say("自动模式首选 "+preferred.ToUpperInvariant());
 }finally{File.Delete(pcm);}
 }
 static List<Anchor> Transcribe(FileStream fs,long off,string f){
 VerifyModel();
 try{Load();return Infer(fs,off,f);}
 catch(Exception e)when(automatic && device=="vulkan" && !cancel){
   StopWorker();
   if(cancel)throw new OperationCanceledException();
   Say("Vulkan 不可用："+e.Message.TrimEnd('。')+"。改用 CPU 从头重试。");
   fs.Position=0;
   device="cpu";
   Load();
   return Infer(fs,off,f);
 }
 }
 static int ok,skip,bad,conf;
 static Stopwatch total=Stopwatch.StartNew();
 static StreamWriter log;
 static Process worker,media;
 static volatile bool cancel;
 static JavaScriptSerializer js=new JavaScriptSerializer();
 static UTF8Encoding utf=new UTF8Encoding(false,true);
 static StringComparer ci=StringComparer.OrdinalIgnoreCase;
 static Dictionary<string,string> files=new Dictionary<string,string>(ci);
 static string[] types="mp3 wav flac m4a aac ogg wma mp4 mkv avi mov webm flv wmv".Split();
 public class Options {
 public string postprocess{get;set;}="script";
 public string layout{get;set;}="v14";
 public string[] formats{get;set;} public string mode{get;set;} public string suffix{get;set;} public string existing{get;set;}
 public bool recursive{get;set;} public bool srt_bom{get;set;}
 public int pause_ms{get;set;} public int max_cue_ms{get;set;} public int max_chars_per_line{get;set;} public int max_lines{get;set;}
 }
 static Options cfg;
 static void Say(string s){Console.WriteLine(s);lock(log)log.WriteLine(DateTime.Now.ToString("HH:mm:ss.fff ")+s);}
 static void Fail(string s){bad++;Say("失败 "+s);}
 static void Kill(Process p){try{if(p!=null&&!p.HasExited)p.Kill();}catch{}}
 static string Q(string x){if(x.Contains("\""))throw new Exception("非法路径");return "\""+x+"\"";}
 static Process Start(string exe,string args,bool pipe=false){
 if(cancel)throw new OperationCanceledException();
 if(privateWork && (exe=="ffprobe"||exe=="ffmpeg"))args="-protocol_whitelist file,pipe "+args;
 if(exe=="haas-cpu" || exe=="haas-vulkan"){
   var libraries=exe=="haas-cpu"?new[]{"vcomp140","msvcp140","vcruntime140"}:new[]{"vcomp140"};
   foreach(var name in libraries)
     if(!File.Exists(Path.Combine(root,"bin",name+".dll")))throw new Exception("缺失运行库 bin\\"+name+".dll");
 }
 string program=exe=="fusion"?Path.Combine(root,"desktop","runtime","python.exe"):Path.Combine(root,"bin",exe+".exe");
 var p=new Process{StartInfo=new ProcessStartInfo(program,args){WorkingDirectory=root,UseShellExecute=false,CreateNoWindow=true,RedirectStandardInput=pipe,RedirectStandardOutput=true,RedirectStandardError=true,StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8}};
 p.ErrorDataReceived+=(s,e)=>{if(e.Data!=null)Say(exe+" "+e.Data);};p.Start();p.BeginErrorReadLine();return p;
 }
 static string Run(string exe,string args){
 using(var p=media=Start(exe,args)){string s=p.StandardOutput.ReadToEnd();p.WaitForExit();if(p.ExitCode!=0)throw new Exception(exe+" 错误 "+p.ExitCode);return s;}
 }
 public class StreamInfo{public int index{get;set;}public string codec_type{get;set;}public string start_time{get;set;}public Dictionary<string,int> disposition{get;set;}}
 public class Probe{public StreamInfo[] streams{get;set;}public StreamInfo format{get;set;}}
 static double Sec(string v){double t;return double.TryParse(v,NumberStyles.Float,CultureInfo.InvariantCulture,out t)?t:0;}
 static long Decode(string f,string pcm){
 var probe=js.Deserialize<Probe>(Run("ffprobe","-v error -show_entries stream=index,codec_type,start_time:stream_disposition=default:format=start_time -of json "+Q(f)));
 var a=probe.streams.Where(z=>z.codec_type=="audio"&&(track==""||z.index.ToString()==track)).OrderByDescending(z=>z.disposition?["default"]??0).FirstOrDefault();
 if(a==null)throw new Exception("无可用音轨 "+track);
 long offset=a.start_time==null?0:(long)Math.Round((Sec(a.start_time)-Sec(probe.format?.start_time))*16000);
 streamIndex=a.index;
 Say($"音轨 {a.index} 偏移 {offset} samples");
 Run("ffmpeg","-nostdin -v error -xerror -i "+Q(f)+" -map 0:"+a.index+" -vn -ac 1 -ar 16000 -f s16le "+Q(pcm));return offset;
 }
 const string modelUrl="https://huggingface.co/third-intelligence/Haas-ja-v1.5-GGUF/resolve/eee41edbda83f73f995d07d05a6e4444dbb32255/haas-ja-v1.5-f16.gguf";
 const long modelSize=1235063584;
 static void CheckModel(string path){
 using(var h=new SHA256Cng())using(var f=File.OpenRead(path))
 if(f.Length!=modelSize||BitConverter.ToString(h.ComputeHash(f)).Replace("-","").ToLowerInvariant()!="080e6402dfdedc048c686107aa5b0f8747d83dd7521f0c110df236374f48dd42")
 throw new Exception("模型校验失败。请移走损坏的文件再重试："+path);
 }
 static void DownloadModel(string path){
 string part=path+"."+Guid.NewGuid().ToString("N")+".part";
 try{
 Directory.CreateDirectory(Path.GetDirectoryName(path));
 Say("首次转录需从 Hugging Face 下载约 1.23 GB 的日语模型。"+modelUrl);
 Say("下载模型 0%");
 System.Net.ServicePointManager.SecurityProtocol=System.Net.SecurityProtocolType.Tls12;
 var req=(System.Net.HttpWebRequest)System.Net.WebRequest.Create(modelUrl);
 req.Timeout=90000;
 req.ReadWriteTimeout=90000;
 using(var response=(System.Net.HttpWebResponse)req.GetResponse()){
 if(response.ResponseUri.Scheme!="https" || (response.ContentLength>=0 && response.ContentLength!=modelSize))
 throw new IOException("下载地址或文件大小异常");
 using(var input=response.GetResponseStream())
 using(var output=new FileStream(part,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
 byte[] buf=new byte[131072]; int n,last=0;
 while((n=input.Read(buf,0,buf.Length))>0){
 if(cancel)throw new OperationCanceledException();
 if(output.Position+n>modelSize)throw new IOException("模型文件过大");
 output.Write(buf,0,n);
 int progress=(int)(100*output.Position/modelSize);
 if(progress>=last+2){Say("下载模型 "+progress+"%");last=progress;}
 }
 }
 }
 CheckModel(part);
 try{File.Move(part,path);}catch(IOException)when(File.Exists(path)){CheckModel(path);}
 Say("模型校验通过");
 }catch(Exception e)when(!cancel){
 throw new Exception("下载失败："+e.Message+"。请重试或手动下载 "+modelUrl+" 到 "+path);
 }finally{if(File.Exists(part))File.Delete(part);}
 }
 static void VerifyModel(){
 if(verified)return;
 var path=Path.Combine(root,"models","haas-ja-v1.5-f16.gguf");
 if(File.Exists(path))CheckModel(path);else DownloadModel(path);
 verified=true;
 }
 static void Load(){
 if(worker!=null&&!worker.HasExited)return;
 var sw=Stopwatch.StartNew();
 VerifyModel();
 string exe="haas-"+device;
 Say("启动后端 "+device);
 worker=Start(exe,device,true);
 var loading=worker.StandardOutput.ReadLineAsync();
 if(!loading.Wait(TimeSpan.FromMinutes(5))){Kill(worker);throw new Exception(device+" 启动超时");}
 var ready=loading.GetAwaiter().GetResult();
 if(ready==null||!ready.StartsWith("READY ")||(device=="vulkan"&&!ready.StartsWith("READY Vulkan",StringComparison.OrdinalIgnoreCase))){
 StopWorker();
 throw new Exception(device+" 初始化失败，请检查驱动、显存及 bin 运行库");
 }
 Say(ready+" samples/frame 初始化 "+sw.ElapsedMilliseconds+"ms");
 }
 class Anchor{public long t;public string s;}
 class Cue{public long a,b;public string s;public bool @lock{get;set;}}
 static List<Anchor> Infer(FileStream fs,long off,string f){
 var anchors=new List<Anchor>();long n=fs.Length/2;
 var p=worker;
 var send=Task.Run(()=>{var o=p.StandardInput.BaseStream;var bytes=BitConverter.GetBytes(n);o.Write(bytes,0,8);fs.CopyTo(o);o.Flush();});
 try{
 using(var trace=debug?new StreamWriter(Path.Combine(root,"logs",Guid.NewGuid()+".jsonl"),false,utf):null){
 while(true){
 string row=p.StandardOutput.ReadLine();if(row=="DONE")break;
 if(row==null)throw new Exception(device+" 推理异常退出");
 var x=row.Split('\t');long v=long.Parse(x[1]);
 if(x[0]=="B"){Say($"进度 {long.Parse(x[2])/16000.0:F2}/{n/16000.0:F2}s");trace?.WriteLine(js.Serialize(new{f,start=v,end=long.Parse(x[2]),text=x[3]}));}
 else{
 trace?.WriteLine(js.Serialize(new{sample=v,id=int.Parse(x[2]),duration=int.Parse(x[3]),text=x[4]}));
 if(x[4]=="")continue;
 long t=Math.Max(0,(v+off)/16);
 if(anchors.Count>0&&(t==anchors.Last().t||Regex.IsMatch(x[4],@"^[。、！？!?，…」』]+$")))anchors.Last().s+=x[4];
 else anchors.Add(new Anchor{t=t,s=x[4]});
 }
 }
 }
 send.GetAwaiter().GetResult();return anchors;
 }catch{Kill(p);try{send.Wait();}catch{}throw;}
 }
 static List<string> Chars(string s){var l=new List<string>();var it=StringInfo.GetTextElementEnumerator(s);while(it.MoveNext())l.Add(it.GetTextElement());return l;}
 static string Wrap(string s){
 var a=Chars(s);int w=cfg.max_chars_per_line;
 for(int i=w;i<a.Count;i+=w+1){
 int k=i;if("。、！？!?」』".Contains(a[k]))k++;
 else for(int j=i-1;j>=i-w/3;j--)if("、。！？ ".Contains(a[j])){k=j+1;break;}
 if(k>=a.Count)break;
 if(a.Count-k>(cfg.max_lines-a.Count(x=>x=="\n")-1)*w)k=i;
 a.Insert(k,"\n");i=k;
 }return string.Concat(a);
 }
 // V14 groups whole original cues. No changes to inference or token timestamps.
 static readonly Regex Reaction = new Regex(@"\A[あぁいぃうぅえぇおぉんはふっンァアッー〜～…、。!！?？]+\z");
 static List<Cue> ReadingLayout(List<Cue> input,long limit){
    int n=input.Count;
    var cost=new double[n+1];
    var next=new int[n];
    var selected=new Cue[n];
    // Evaluate each split with the time actually available for reading.
    for(int i=n-1;i>=0;--i){
        long start=input[i].a;
        string text="";
        double join=0;
        cost[i]=double.PositiveInfinity;
        for(int j=i;j<n;++j){
            Cue item=input[j];
            if(j>i){
                long gap=item.a-input[j-1].b;
                if(gap>1000 || "。！？?!」』".IndexOf(text[text.Length-1])>=0 ||
                   item.b-start>8000 || Chars(text+item.s).Count>48) break;
                join+=Math.Max(0L,gap-600)/800.0;
                if(item.a-start>1800 && text[text.Length-1]=='、' &&
                   Reaction.IsMatch(item.s) && !Reaction.IsMatch(text)) join+=1.1;
            }
            text+=item.s;
            long following=j+1<n?input[j+1].a:limit;
            long end=Math.Max(item.b,Math.Min(item.b+1000,Math.Min(following,limit)));
            double t=(end-start)/1000.0;
            double score=.65 + 1.25*Math.Pow(Math.Max(0,1.85-t),2)
                          + 4*Math.Max(0,1-t) + .50*Math.Pow(Math.Max(0,t-4.15),2);
            if(j+1<n && following-item.b<=1000 && "、。，！？!?」』".IndexOf(text[text.Length-1])<0)
                score+=.48;
            double totalScore=score+join+cost[j+1];
            if(totalScore<cost[i]){
                cost[i]=totalScore;
                next[i]=j+1;
                selected[i]=new Cue{a=start,b=end,s=text};
            }
        }
    }
    // Apply the 300 ms rule only after choosing the groups. Never shift starts.
    var output=new List<Cue>();
    for(int i=0;i<n;i=next[i]){
        Cue cue=selected[i];
        if(next[i]<n){
            long gap=input[next[i]].a-cue.b;
            if(gap>0 && gap<=300) cue.b=input[next[i]].a;
        }
        output.Add(cue);
    }
    return output;
 }
 static List<Cue> Layout(List<Anchor> z,long limit){
    var raw=OriginalLayout(z,limit);
    return cfg.layout=="v14"?ReadingLayout(raw,limit):raw;
 }
 static string ReadingWrap(string text){
    var chars=Chars(text);
    if(chars.Count<=24)return text;
    // A custom base configuration may yield an indivisible cue over 48 characters.
    if(chars.Count>48)return Wrap(text);
    int cut=24;
    double best=double.PositiveInfinity;
    for(int k=Math.Max(1,chars.Count-24);k<=24;++k){
        if("、。？！!?ぁぃぅぇぉゃゅょっー".Contains(chars[k]))continue;
        double penalty=Math.Abs(k-chars.Count/2.0)-("、，".Contains(chars[k-1])?9:0);
        if(penalty<best){cut=k;best=penalty;}
    }
    chars.Insert(cut,"\n");
    return string.Concat(chars);
 }
 static List<Cue> OriginalLayout(List<Anchor> z,long limit){
 var list=new List<Cue>();string s="";long first=0,last=0;
 Action close=()=>{
 if(s.Length==0)return;
 long a=Math.Max(list.Count==0?0:list.Last().b,first-240);
 long b=Math.Min(limit,Math.Min(a+cfg.max_cue_ms,last+120));
 if(b<=a||b-a<10){if(list.Count==0)throw new Exception("时间轴超出音频");list.Last().s+=s;}
 else list.Add(new Cue{a=a,b=b,s=s});s="";
 };
 foreach(var e in z){
 if(s.Length>0&&(e.t-last>=cfg.pause_ms||e.t-first+360>cfg.max_cue_ms||Chars(s+e.s).Count>cfg.max_chars_per_line*cfg.max_lines||Regex.IsMatch(s,@"[。！？!?]$")&&e.t-first>=400)){
 close();if(list.Count>0)list.Last().b=Math.Max(list.Last().a+10,Math.Min(list.Last().b,e.t-40));
 }
 if(s=="")first=e.t;last=e.t;s+=e.s;
 }close();return list;
 }
 static string Stamp(long t,string fmt)=>fmt=="lrc"?$"[{t/60000:00}:{t/1000%60:00}.{t/10%100:00}]":$"{t/3600000:00}:{t/60000%60:00}:{t/1000%60:00}{(fmt=="srt"?",":".")}{t%1000:000}";
 static string Render(List<Cue> cues,string fmt){
 var sb=new StringBuilder();int i=0;
 if(fmt=="vtt")sb.AppendLine("WEBVTT").AppendLine();
 foreach(var c in cues){
 if(fmt=="txt"){sb.Append(c.s);continue;}
 if(fmt=="lrc"){sb.AppendLine(Stamp(c.a,fmt)+c.s);continue;}
 if(fmt=="srt")sb.AppendLine((++i).ToString());
 sb.AppendLine(Stamp(c.a,fmt)+" --> "+Stamp(c.b,fmt));
 string s=(cfg.layout=="v14"?ReadingWrap(c.s):Wrap(c.s)).Replace("\n","\r\n");if(fmt=="vtt")s=s.Replace("&","&amp;").Replace("<","&lt;").Replace(">","&gt;");
 sb.AppendLine(s).AppendLine();
 }return sb.ToString();
 }
 static bool Valid(string path,string fmt){
 try{
 string s=File.ReadAllText(path,utf).Replace("\r\n","\n").TrimEnd();
 if(string.IsNullOrWhiteSpace(s)||s.Contains("\0"))return false;
 if(fmt=="txt")return true;
 long prev=-1;
 if(fmt=="lrc"){
 foreach(var l in s.Split('\n')){
 var m=Regex.Match(l,@"^\[(\d+):([0-5]\d)\.(\d\d)\]\s*\S");
 if(!m.Success)return false;
 long t=long.Parse(m.Groups[1].Value)*6000+int.Parse(m.Groups[2].Value)*100+int.Parse(m.Groups[3].Value);
 if(t<=prev)return false;prev=t;
 }return true;}
 if(fmt=="vtt"){if(!s.StartsWith("WEBVTT\n\n"))return false;s=s.Substring(8);}
 int i=0;string pat=@"(\d{2,}):([0-5]\d):([0-5]\d)"+(fmt=="srt"?",":@"\.")+@"(\d{3})";
 foreach(var block in Regex.Split(s,"\n{2,}")){
 var lines=block.Split('\n');int j=fmt=="srt"?1:0;
 if(lines.Length<=j+1||j==1&&lines[0]!=(++i).ToString()||string.IsNullOrWhiteSpace(lines[j+1]))return false;
 var m=Regex.Match(lines[j],"^"+pat+" --> "+pat+"$");if(!m.Success)return false;
 Func<int,long> num=k=>long.Parse(m.Groups[k].Value);
 Func<int,long> time=k=>num(k)*3600000+num(k+1)*60000+num(k+2)*1000+num(k+3);
 if(time(1)<prev||time(1)>=time(5))return false;prev=time(5);
 }return true;
 }catch{return false;}
 }
 static void Add(string f,string rel=""){
 try{
 f=Path.GetFullPath(f);
 if(!File.Exists(f)&&!Directory.Exists(f)){Fail("不存在 "+f);return;}
 if((File.GetAttributes(f)&FileAttributes.ReparsePoint)!=0){skip++;Say("跳过重解析点 "+f);return;}
 if(File.Exists(f)){
 if(!types.Contains(Path.GetExtension(f).TrimStart('.'),ci)){Fail("不支持 "+f);return;}
 if(!files.ContainsKey(f))files.Add(f,rel);return;
 }
 var dir=new DirectoryInfo(f);
 if(new[]{"输出","temp","tmp",".tmp","$RECYCLE.BIN"}.Contains(dir.Name,ci))return;
 string sub=Path.Combine(rel,dir.Name.Replace(":",""));
 foreach(var x in dir.GetFileSystemInfos().OrderBy(x=>x.Name,ci)){
 if(x is DirectoryInfo?cfg.recursive:types.Contains(x.Extension.TrimStart('.'),ci))Add(x.FullName,sub);
 }
 }catch(Exception ex){Fail(ex.Message);}
 }
 static bool privateWork;
 static string logRoot=Path.Combine(root,"logs");
 static string Record(string path)=>Path.Combine(logRoot,"index",Hash(path)+".txt");
 static string Fingerprint(string path){using(var h=new SHA256Cng())using(var s=File.OpenRead(path))return Convert.ToBase64String(h.ComputeHash(s));}
 static bool KnownOther(string path,string f){
 string rec=Record(path);return File.Exists(path)&&File.Exists(rec)&&File.ReadLines(rec).FirstOrDefault()!=Hash(f);
 }
 static bool Intact(string path){
 string rec=Record(path);return !File.Exists(rec)||File.ReadLines(rec).Skip(1).FirstOrDefault()==Fingerprint(path);
 }
 static string scriptArg="",bankDir="";
 static bool collecting;
 static int streamIndex;
 static string StateKey(string f)=>Hash(f+"|"+track);
 static string Number(string name){
    var m=Regex.Match(name.Normalize(NormalizationForm.FormKC),@"^\s*[【\[（(]?\s*(?:#|第|トラック|track|台本|tr|part)?[ _.\-]*0*(\d+)(?!\d)",RegexOptions.IgnoreCase);
    return m.Success?m.Groups[1].Value:"";
 }
 static string FindScript(string f){
    if(cfg.postprocess=="off"&&!collecting)return null;
    if(File.Exists(scriptArg))return scriptArg;
    string dir=Path.GetDirectoryName(f),name=Path.GetFileNameWithoutExtension(f),num=Number(name);
    string project=Path.GetDirectoryName(dir);
    var dirs=new List<string>();
    if(scriptArg!="")dirs.Add(scriptArg);
    else{
        dirs.Add(dir);
        foreach(var home in new[]{dir,project}.Where(x=>x!=null))
            foreach(var relative in new[]{@"元になった小説\テキスト","テキスト","台本","台詞","script","scripts"})
                dirs.Add(Path.Combine(home,relative));
    }
    foreach(string d in dirs.Distinct(ci)){
        if(!Directory.Exists(d))continue;
        foreach(string suffix in new[]{".script.txt",".台本.txt",".txt"}){
            string candidate=Path.Combine(d,name+suffix);
            if(File.Exists(candidate)&&!File.Exists(Record(candidate)))return candidate;
        }
        if(num=="")continue;
        var hit=Directory.EnumerateFiles(d,"*.txt")
          .Where(p=>!File.Exists(Record(p))&&Number(Path.GetFileNameWithoutExtension(p))==num)
          .Where(p=>!ci.Equals(dir,d)||Regex.IsMatch(Path.GetFileNameWithoutExtension(p).Normalize(NormalizationForm.FormKC),
              @"^(?:[【\[]?(?:トラック|track|台本)|#?\d+([】\]]|$))",RegexOptions.IgnoreCase))
          .Where(p=>!p.EndsWith(".haas.txt",StringComparison.OrdinalIgnoreCase)).Take(2).ToArray();
        if(hit.Length>1)throw new Exception("台本重名，请使用 --script 明确指定 "+d);
        if(hit.Length==1)return hit[0];
    }
    if(scriptArg!=""||collecting||cfg.postprocess=="full")throw new Exception("未找到对应台本 "+f);
    return null;
 }
 static List<Cue> ScriptLayout(string f,string script,List<Anchor> events,long limit,long off){
    string key=Guid.NewGuid().ToString("N"),job=Path.Combine(temp,key+".json"),result=Path.Combine(temp,key+".out"),wav=Path.Combine(temp,key+".wav");
    if(off!=0&&(collecting||cfg.postprocess=="full"))throw new Exception("有流偏移时请使用 script 模式");
    try{
        Run("ffmpeg","-nostdin -v error -xerror -i "+Q(f)+" -map 0:"+streamIndex+" -vn -ac 2 -ar 12000 -c:a pcm_s16le -rf64 auto "+Q(wav));
        var raw=OriginalLayout(events,limit);
        string audit=debug?Path.Combine(root,"logs",key+".fusion.json"):null;
        var json=new JavaScriptSerializer{MaxJsonLength=int.MaxValue};
        File.WriteAllText(job,json.Serialize(new{script,wav,offset=off/16,rows=raw,result,audit,
            mode=collecting?"bank":cfg.postprocess,events=collecting?events:null,bank=bankDir,key=StateKey(f)}),utf);
        Say("台本 "+script);
        string report=Run("fusion","-B -X utf8 -m fusion "+Q(job));
        Say("后处理 "+report.Trim());
        if(collecting)return new List<Cue>();
        var fused=json.Deserialize<List<Cue>>(File.ReadAllText(result,utf));
        long last=0;
        foreach(var c in fused){
            if(c.a<last||c.a>=c.b||c.b>limit+1||string.IsNullOrWhiteSpace(c.s))throw new Exception("台本时间轴异常");
            last=c.b;
        }
        if(fused.Count==0)throw new Exception("台本结果为空");
        if(cfg.layout!="v14")return fused;
        // Apply reading layout only to dialogue, bounded by immutable script peaks.
        var res=new List<Cue>();var speech=new List<Cue>();
        foreach(var c in fused){
            if(!c.@lock){speech.Add(c);continue;}
            if(speech.Count>0){res.AddRange(ReadingLayout(speech,c.a));speech.Clear();}
            res.Add(c);
        }
        if(speech.Count>0)res.AddRange(ReadingLayout(speech,limit));
        if(string.Concat(res.Select(c=>c.s))!=string.Concat(fused.Select(c=>c.s)))throw new Exception("台本排版回拼失败");
        return res;
    }finally{
        foreach(string path in new[]{wav,job,result})if(File.Exists(path))File.Delete(path);
    }
 }

 // NTFS limits each component to 255 UTF-16 code units, independently of path length.
 static string OutputPath(string stem,string suffix){
 string name=Path.GetFileName(stem);
 if(name.Length+suffix.Length<=255)return stem+suffix;
 string tail="-"+Hash(name)+suffix;
 int keep=255-tail.Length;
 if(char.IsHighSurrogate(name[keep-1]))keep--;
 return Path.Combine(Path.GetDirectoryName(stem),name.Substring(0,keep)+tail);
 }
 static void ProcessOne(string f,string stem){
 if(new[]{"srt","vtt","lrc","txt"}.Any(ext=>KnownOther(OutputPath(stem,"."+ext),f)))stem+=Path.GetExtension(f)+"-"+Hash(f);
 var sw=Stopwatch.StartNew();
 var missing=new Dictionary<string,string>();bool conflict=false;
 string script=FindScript(f);
 if(script==null&&cfg.postprocess=="script")Say("无台本，保留 HAAS 原流程");
 foreach(var fmt in collecting?new string[0]:cfg.formats){
 string path=OutputPath(stem,"."+fmt);
 if(ci.Equals(path,script))path=OutputPath(stem,".haas."+fmt);
 if(!path.StartsWith(stem+".",StringComparison.OrdinalIgnoreCase))Say("文件名超限，字幕名已缩短 "+path);
 if(ci.Equals(path,script))throw new Exception("输出与台本同名，请使用 --central");
 if(!File.Exists(path)&&!Directory.Exists(path))missing.Add(fmt,path);
 else if(!KnownOther(path,f)&&Valid(path,fmt)&&Intact(path))Say("保留已有字幕（可能来自 Whisper，补齐时版本可能不同） "+path);
 else{conflict=true;Say("冲突，保留损坏或无法验证的目标 "+path);}
 }
 if(conflict){conf++;return;}
 if(!collecting&&missing.Count==0){skip++;return;}
 if(!collecting)Directory.CreateDirectory(Path.GetDirectoryName(stem));
 var pcm=Path.Combine(temp,Guid.NewGuid()+".pcm");
 try{
 long off=Decode(f,pcm);long decode=sw.ElapsedMilliseconds;
 using(var fs=File.OpenRead(pcm)){
 if(fs.Length<640)throw new Exception("没有可解码音频");
 long n=fs.Length/2;
 byte[] buf=new byte[65536];int len;
 while((len=fs.Read(buf,0,buf.Length))>0&&!buf.Take(len).Any(v=>v!=0)){}
 if(len==0){skip++;Say("无语音，全静音");return;}
 fs.Position=0;bool cold=worker==null||worker.HasExited;
 var clock=Stopwatch.StartNew();var events=Transcribe(fs,off,f);long infer=clock.ElapsedMilliseconds;
 if(script!=null&&events.Count==0)throw new Exception("无识别锚点，不能匹配台本");
 var cues=script==null?Layout(events,(n+off)/16):ScriptLayout(f,script,events,(n+off)/16,off);
 if(collecting){ok++;return;}
 if(debug)File.WriteAllLines(Path.Combine(root,"logs",Guid.NewGuid()+".cues.jsonl"),cues.Select(c=>js.Serialize(new{f,start_ms=c.a,end_ms=c.b,text=c.s})),utf);
 if(cues.Count==0||!Regex.IsMatch(string.Concat(cues.Select(c=>c.s)),@"[\p{L}\p{N}]")){skip++;Say("无语音");return;}
 foreach(var p in missing){
 if(cancel)throw new OperationCanceledException();
 string tmp=Path.Combine(Path.GetDirectoryName(p.Value),".haas-"+Guid.NewGuid().ToString("N")+".tmp");
 try{
 string content=Render(cues,p.Key);
 using(var output=new StreamWriter(new FileStream(tmp,FileMode.CreateNew,FileAccess.Write),new UTF8Encoding(cfg.srt_bom&&p.Key=="srt")))output.Write(content);
 if(!Valid(tmp,p.Key)||File.ReadAllText(tmp,utf)!=content)throw new Exception("写入校验失败 "+p.Value);
 File.Move(tmp,p.Value);
 try{File.WriteAllLines(Record(p.Value),new[]{Hash(f),Fingerprint(p.Value)},utf);}catch{Say("无法保存字幕校验记录 "+p.Value);}
 Say("生成 "+p.Value);
 }finally{if(File.Exists(tmp))File.Delete(tmp);}
 }
 ok++;Say($"{(cold?"冷启动":"热运行")} 解码 {decode}ms 推理(含初始化) {infer}ms 排版写入 {clock.ElapsedMilliseconds-infer}ms 总计 {sw.ElapsedMilliseconds}ms RTFx {n/16000.0/sw.Elapsed.TotalSeconds:F2}");
 }
 }finally{if(File.Exists(pcm))File.Delete(pcm);}
 }
 static IEnumerable<string> Split(string line){
 bool quote=false;var part=new StringBuilder();
 foreach(char c in line){
 if(c=='"')quote=!quote;
 else if(!quote&&(c==' '||c=='\t')){if(part.Length>0){yield return part.ToString();part.Clear();}}
 else part.Append(c);
 }
 if(quote)throw new Exception("双引号不完整");
 if(part.Length>0)yield return part.ToString();
 }
 static int Main(string[] args){
 SetErrorMode(0x8003);
 Console.OutputEncoding=new UTF8Encoding(false);Console.InputEncoding=new UTF8Encoding(false);
 CultureInfo.CurrentCulture=CultureInfo.InvariantCulture;
 string outputDir=null;
 bool desktopResult=false;
 if(args.Length>=2 && args[0]=="--output-dir"){
   privateWork=true;
   outputDir=Path.GetFullPath(args[1]);
   logRoot=Path.Combine(outputDir,"logs");
   args=args.Skip(2).ToArray();
 }
 string logs=logRoot;Directory.CreateDirectory(Path.Combine(logs,"index"));
 try{log=new StreamWriter(Path.Combine(logs,"latest.log"),false,utf);}
 catch(IOException){log=new StreamWriter(Path.Combine(logs,Guid.NewGuid()+".log"),false,utf);}
 log.AutoFlush=true;
 Console.CancelKeyPress+=(s,e)=>{e.Cancel=true;cancel=true;Kill(media);Kill(worker);};
 try{
 string json=File.ReadAllText(Path.Combine(root,"config.json"),utf);
 try{
 var map=js.Deserialize<Dictionary<string,object>>(json);
 if(!(map["srt_bom"] is bool)||!(map["recursive"] is bool)||new[]{"max_lines","max_cue_ms","pause_ms","max_chars_per_line"}.Any(k=>!(map[k] is int)))throw new Exception("字段类型错误");
 if(!map.ContainsKey("postprocess"))map["postprocess"]="script";
 if(!(map["postprocess"] is string)||!new[]{"off","script","full"}.Contains((string)map["postprocess"]))throw new Exception("postprocess 只能为 off、script、full");
 if(!map.ContainsKey("layout"))map["layout"]="v14";
 var fields=typeof(Options).GetProperties();
 if(fields.Any(p=>!map.ContainsKey(p.Name))||map.Count!=fields.Length)throw new Exception("字段不全或有未知字段");
 if(!(map["layout"] is string)||((string)map["layout"]!="v14"&&(string)map["layout"]!="original"))
    throw new Exception("layout 只能为 v14 或 original");
 cfg=js.Deserialize<Options>(json);
 if(cfg.mode!="verbatim"||cfg.existing!="skip_valid_per_format"||cfg.suffix!=""&&cfg.suffix!=".haas"||cfg.pause_ms<100||cfg.max_cue_ms<500||cfg.max_chars_per_line<4||cfg.max_chars_per_line>500||cfg.max_lines<1||cfg.max_lines>10)throw new Exception("参数范围错误");
 CheckFormats();
 }catch(Exception ex){throw new Exception("配置无效 "+ex.Message);}
 var paths=new List<string>();
 for(int i=0;i<args.Length;i++){
 switch(args[i]){
 case "--script":scriptArg=Path.GetFullPath(args[++i]);break;
 case "--desktop-result":desktopResult=true;break;
 case "--postprocess":cfg.postprocess=args[++i];break;
 case "--build-bank":collecting=true;bankDir=Path.GetFullPath(args[++i]);break;
 case "--bank":bankDir=Path.GetFullPath(args[++i]);break;
 case "--check":check=true;break;
 case "--auto":automatic=true;device="vulkan";break;
 case "--cpu":automatic=false;device="cpu";break;
 case "--cuda":automatic=true;device="vulkan";break; // Legacy GPU launcher
 case "--vulkan":automatic=false;device="vulkan";break;
 case "--drop":drop=true;break;
 case "--central":central=true;break;
 case "--debug":debug=true;break;
 case "--haas":cfg.suffix=".haas";break;
 case "--track":track=uint.Parse(args[++i]).ToString();break;
 case "--formats":cfg.formats=args[++i].Split(',');CheckFormats();break;
 case "--list":paths.AddRange(File.ReadAllLines(args[++i],utf).Where(x=>x.Length>0).Select(x=>x.Trim('"')));break;
 default:paths.Add(args[i]);break;
 }}
 if(check){EnvironmentCheck();return 0;}
 if(drop){
 string raw=Environment.GetEnvironmentVariable("HAAS_RAW")??"",self=Environment.GetEnvironmentVariable("HAAS_SELF");
 var match=Regex.Match(raw,@"(?i)[ \t]/c[ \t]*(.*)$");var body=match.Groups[1].Value;
 if(body.StartsWith("\"\"")&&body.EndsWith("\""))body=body.Substring(1,body.Length-2);
 foreach(var key in new[]{Q(self),self})if(body.StartsWith(key,StringComparison.OrdinalIgnoreCase)){paths.AddRange(Split(body.Substring(key.Length)));break;}
 if(paths.Count==0){Console.WriteLine("请拖入文件或目录，或粘贴路径后回车（长列表可用 EXE --list）");var input=Console.ReadLine()??"";if(File.Exists(input)||Directory.Exists(input))paths.Add(input);else paths.AddRange(Split(input));}
 }
 if(paths.Count==0)throw new Exception("用法 Haas.exe [--auto|--cpu|--vulkan] [--formats srt,vtt,lrc,txt] [--central] [--haas] [--track N] [--postprocess off|script|full] [--script 台本或目录] [--build-bank 目录|--bank 目录] 文件或目录，或 --list 清单");
 if(!new[]{"off","script","full"}.Contains(cfg.postprocess))throw new Exception("请使用 --postprocess off|script|full");
 if(scriptArg!=""&&!File.Exists(scriptArg)&&!Directory.Exists(scriptArg))throw new Exception("指定台本不存在 "+scriptArg);
 if(scriptArg!=""&&cfg.postprocess=="off")throw new Exception("--script 和 off 不能同时使用");
 if(collecting)Directory.CreateDirectory(bankDir);
 else if(cfg.postprocess=="full"&&!Directory.Exists(bankDir))throw new Exception("full 模式请传入 --bank 参考库目录，先用 --build-bank 建库");
 Say("后处理 "+(collecting?"bank":cfg.postprocess));
 Say("Haas-ja-v1.5-f16.gguf verbatim 请求 "+(automatic?"auto":device)+" "+string.Join(",",cfg.formats)+" layout="+cfg.layout);
 temp=Path.Combine(Path.GetTempPath(),"Haas-"+Guid.NewGuid());Directory.CreateDirectory(temp);
 foreach(string f in paths)Add(f);
 if(desktopResult&&(!privateWork||files.Count!=1))throw new Exception("内部输出仅用于单个音频任务");
 if(File.Exists(scriptArg)&&files.Count!=1)throw new Exception("多文件请指定台本目录");
 var plan=files.ToDictionary(x=>x.Key,x=>Path.Combine(outputDir??(central?Path.Combine(root,"输出",x.Value):Path.GetDirectoryName(x.Key)),desktopResult?"result":Path.GetFileNameWithoutExtension(x.Key)+(outputDir==null?cfg.suffix:"")),ci);
 var coll=new HashSet<string>(plan.Values.GroupBy(x=>x,ci).Where(g=>g.Count()>1).Select(g=>g.Key),ci);
 var siblings=new HashSet<string>(ci);
 if(!central && outputDir==null)foreach(var dir in files.Keys.Select(f=>Path.GetDirectoryName(f)).Distinct(ci)){
 try{foreach(var g in Directory.EnumerateFiles(dir).Where(x=>types.Contains(Path.GetExtension(x).TrimStart('.'),ci)).GroupBy(x=>Path.Combine(dir,Path.GetFileNameWithoutExtension(x)+cfg.suffix),ci))if(g.Count()>1)siblings.Add(g.Key);}catch(IOException){}catch(UnauthorizedAccessException){}
 }
 foreach(var f in files.Keys)if(coll.Contains(plan[f])||siblings.Contains(plan[f]))plan[f]+=Path.GetExtension(f)+"-"+Hash(f);
 int seq=0;
 foreach(var item in plan){
 if(cancel)break;
 Say($"[{++seq}/{plan.Count}] {item.Key}");
 try{ProcessOne(item.Key,item.Value);}catch(Exception e){Fail(item.Key+" "+e.Message);}
 }
 }catch(Exception ex){Fail(ex.Message);}
 finally{
 StopWorker();
 try{if(temp!=null)Directory.Delete(temp);}catch{Say("临时目录未清空 "+temp);}
 if(!check)Say($"成功 {ok} 跳过 {skip} 冲突 {conf} 失败 {bad} 耗时 {total.Elapsed.TotalSeconds:F2}s");log.Dispose();
 }
 return cancel||bad+conf>0?1:0;
 }
 static string Hash(string f){using(var h=new SHA256Cng())return BitConverter.ToString(h.ComputeHash(utf.GetBytes(f.ToUpperInvariant())),0,5).Replace("-","");}
 static void CheckFormats(){if(cfg.formats==null||cfg.formats.Length==0||cfg.formats.Distinct().Count()!=cfg.formats.Length||cfg.formats.Except(new[]{"srt","vtt","lrc","txt"}).Any())throw new Exception("格式无效");}
}

