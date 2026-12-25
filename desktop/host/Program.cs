using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using Microsoft.UI;
using Microsoft.UI.Windowing;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using AppColor = Windows.UI.Color;

namespace HaasDesktop;

static class Program
{
    [STAThread]
    static void Main(string[] args)
    {
        // Windows App SDK self-contained single-file apps extract their native
        // WinRT payload beside the executable at startup. This variable must
        // be present before the first Windows App SDK API is touched.
        Environment.SetEnvironmentVariable("MICROSOFT_WINDOWSAPPRUNTIME_BASE_DIRECTORY", AppContext.BaseDirectory);
        ApplicationConfiguration.Initialize();
        using var mutex = new Mutex(true, @"Local\Haas-ASMR-Desktop", out bool first);
        if (!first) {
            MessageBox.Show("Haas-ASMR 已在运行，请切换到现有窗口。","Haas-ASMR");
            return;
        }
        Application.Run(new Desktop(args));
    }
}

sealed class Desktop : Form
{
    const string Origin = "https://haas.localhost/";
    readonly string root = FindRoot();
    readonly string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Haas-ASMR");
    readonly WebView2 web = new() { DefaultBackgroundColor = Color.White };
    readonly Process worker = new();
    readonly Channel<string> commands = Channel.CreateUnbounded<string>(
        new UnboundedChannelOptions {SingleReader=true, SingleWriter=true});
    readonly System.Windows.Forms.Timer frame = new() {Interval=16};
    readonly System.Windows.Forms.Timer heartbeat = new() {Interval=500};
    System.Threading.Timer? watchdog;
    long lastTick;
    volatile string activity="startup";
    volatile bool closing;
    bool sizing, started, busy, opening;
    AppWindowTitleBar? titleBar;
    bool darkTheme;
    readonly string[] paths;

    static string FindRoot()
    {
        var executable=Environment.ProcessPath;
        var start=string.IsNullOrWhiteSpace(executable)
            ? AppContext.BaseDirectory
            : Path.GetDirectoryName(executable)!;
        var dir = new DirectoryInfo(start);
        while (dir is not null)
        {
            if (File.Exists(Path.Combine(dir.FullName,"desktop","site","index.html")))
                return dir.FullName;
            dir=dir.Parent;
        }
        return AppContext.BaseDirectory;
    }

    public Desktop(string[] args)
    {
        if (Environment.GetEnvironmentVariable("HAAS_ISOLATED_TEST")=="1")
            profile=Directory.CreateTempSubdirectory("HaasPreview-").FullName;
        paths = args.Where(p => File.Exists(p)||Directory.Exists(p)).Select(Path.GetFullPath).ToArray();
        Text = "Haas-ASMR";
        ClientSize = new Size(1150,760);
        MinimumSize = new Size(850,620);
        StartPosition = FormStartPosition.CenterScreen;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        BackColor=Color.White;
        web.Bounds=ClientRectangle;
        Controls.Add(web);
        // Coalesce WM_SIZE bursts. Don't resize the browser synchronously from
        // the native sizing loop or trigger browser layout for title-bar moves.
        ClientSizeChanged+=(_,_)=>QueueResize();
        ResizeBegin+=(_,_)=>{sizing=true;activity="move-size";};
        ResizeEnd+=(_,_)=>{
            sizing=false;
            activity="resize-end";
            if(!closing && IsHandleCreated) BeginInvoke(ApplyBounds);
        };
        DpiChanged+=(_,_)=>{
            ApplyTitleBarInsets();
            QueueResize();
        };
        frame.Tick+=(_,_)=>ApplyBounds();
        heartbeat.Tick+=(_,_)=>Interlocked.Exchange(ref lastTick,Environment.TickCount64);
        Shown += async (_,_) => {
            lastTick=Environment.TickCount64;
            heartbeat.Start();
            watchdog=new System.Threading.Timer(CheckHeartbeat,null,3000,3000);
            try { await Initialize(); }
            catch(Exception ex) {
                Note("startup failure: "+ex);
                MessageBox.Show(this,ex.Message,"Haas-ASMR 启动失败");
                Close();
            }
        };
    }

    protected override void OnHandleCreated(EventArgs e)
    {
        base.OnHandleCreated(e);
        try{
            if(!AppWindowTitleBar.IsCustomizationSupported())return;
            var appWindow=AppWindow.GetFromWindowId(Win32Interop.GetWindowIdFromWindow(Handle));
            titleBar=appWindow.TitleBar;
            titleBar.ExtendsContentIntoTitleBar=true;
            titleBar.PreferredHeightOption=TitleBarHeightOption.Standard;
            ApplyTitleBarTheme();
        }catch(Exception ex){
            titleBar=null;
            Note($"titlebar customization unavailable ({ex.GetType().Name})");
        }
    }

    const int WmNcHitTest = 0x0084;
    const int HtClient = 1;
    const int HtCaption = 2;
    const int HtTop = 12;
    const int HtLeft = 10;
    const int HtRight = 11;
    const int HtBottom = 15;
    const int HtTopLeft = 13;
    const int HtTopRight = 14;
    const int HtBottomLeft = 16;
    const int HtBottomRight = 17;

    [StructLayout(LayoutKind.Sequential)]
    struct NativeRect
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }

    [DllImport("user32.dll")]
    static extern bool GetWindowRect(IntPtr hWnd, out NativeRect rect);

    protected override void WndProc(ref Message m)
    {
        if (m.Msg == WmNcHitTest && WindowState != FormWindowState.Minimized &&
            GetWindowRect(Handle, out var rect))
        {
            var value = m.LParam.ToInt64();
            var x = unchecked((int)(short)(value & 0xffff));
            var y = unchecked((int)(short)((value >> 16) & 0xffff));
            var border = Math.Max(6, (int)Math.Round(8 * DeviceDpi / 96.0));

            var left = x >= rect.Left && x < rect.Left + border;
            var right = x < rect.Right && x >= rect.Right - border;
            var top = y >= rect.Top && y < rect.Top + border;
            var bottom = y < rect.Bottom && y >= rect.Bottom - border;

            if (WindowState == FormWindowState.Normal && (left || right || top || bottom))
            {
                var hit = top
                    ? left ? HtTopLeft : right ? HtTopRight : HtTop
                    : bottom
                        ? left ? HtBottomLeft : right ? HtBottomRight : HtBottom
                        : left ? HtLeft : HtRight;
                m.Result = (IntPtr)hit;
                return;
            }

            // The extended AppWindow title bar is visually part of the WebView.
            // Expose only its empty left/center area as a draggable caption and
            // leave the system buttons on the right to Windows App SDK.
            var titleHeight = Math.Max(32, titleBar?.Height ?? 32);
            var systemButtonsWidth = Math.Max(140, (int)Math.Round(150 * DeviceDpi / 96.0));
            if (y >= rect.Top && y < rect.Top + titleHeight &&
                x < rect.Right - systemButtonsWidth)
            {
                m.Result = (IntPtr)HtCaption;
                return;
            }
        }

        base.WndProc(ref m);
    }

    void ApplyTitleBarTheme()
    {
        if(titleBar is null)return;
        var foreground=darkTheme?AppColor.FromArgb(255,245,245,245):AppColor.FromArgb(255,21,21,21);
        var background=darkTheme?AppColor.FromArgb(255,17,17,17):AppColor.FromArgb(255,255,255,255);
        var hover=darkTheme?AppColor.FromArgb(255,42,42,42):AppColor.FromArgb(255,238,238,238);
        var pressed=darkTheme?AppColor.FromArgb(255,58,58,58):AppColor.FromArgb(255,224,224,224);
        try{
            titleBar.BackgroundColor=background;
            titleBar.InactiveBackgroundColor=background;
            titleBar.ButtonBackgroundColor=AppColor.FromArgb(0,0,0,0);
            titleBar.ButtonInactiveBackgroundColor=AppColor.FromArgb(0,0,0,0);
            titleBar.ButtonForegroundColor=foreground;
            titleBar.ButtonInactiveForegroundColor=foreground;
            titleBar.ButtonHoverBackgroundColor=hover;
            titleBar.ButtonHoverForegroundColor=foreground;
            titleBar.ButtonPressedBackgroundColor=pressed;
            titleBar.ButtonPressedForegroundColor=foreground;
        }catch(Exception ex){
            Note($"titlebar colors unavailable ({ex.GetType().Name})");
        }
    }

    void ApplyTitleBarInsets()
    {
        if(web.CoreWebView2 is not { } view)return;
        var height=titleBar?.Height??0;
        try{
            _=view.ExecuteScriptAsync($"document.documentElement.style.setProperty('--native-titlebar-height','{height}px')");
        }catch(InvalidOperationException){}
    }

    void QueueResize()
    {
        if(closing || WindowState==FormWindowState.Minimized || frame.Enabled)return;
        frame.Start();
    }

    void ApplyBounds()
    {
        if(closing)return;
        frame.Stop();
        // Keep WebView2 and its WebGL glass surfaces at a stable size while
        // Windows emits a stream of live sizing messages. Resize once at
        // WM_EXITSIZEMOVE, after the compositor has settled.
        if(sizing || WindowState==FormWindowState.Minimized || ClientSize.Width<1 || ClientSize.Height<1)return;
        if(web.Bounds!=ClientRectangle){
            activity="resize-browser";
            web.Bounds=ClientRectangle;
        }
        activity="idle";
    }

    void CheckHeartbeat(object? ignored)
    {
        if(closing)return;
        var gap=Environment.TickCount64-Interlocked.Read(ref lastTick);
        if(gap>=3000 && gap<6000) Note($"window delayed {gap}ms phase={activity}");
    }

    // Only record stalls and browser failures. No paths, user data or model requests.
    void Note(string detail)
    {
        try{
            var file=Path.Combine(profile,"window.log");
            if(File.Exists(file) && new FileInfo(file).Length>65536) File.WriteAllText(file,"");
            File.AppendAllText(file,$"{DateTime.Now:O} {detail}\n");
        }catch(IOException){}catch(UnauthorizedAccessException){}
    }

    async Task Initialize()
    {
        var site = Path.Combine(root,"desktop","site");
        if (!File.Exists(Path.Combine(site,"index.html"))) throw new FileNotFoundException("缺少 desktop/site 界面文件。请完整解压。");
        Directory.CreateDirectory(profile);
        var options = new CoreWebView2EnvironmentOptions(
            "--disable-background-networking --disable-component-update --disable-sync --disable-breakpad --disable-features=msEdgeShoppingAssistant,Translate --no-first-run");
        var env = await CoreWebView2Environment.CreateAsync(null,Path.Combine(profile,"WebView"),options);
        await web.EnsureCoreWebView2Async(env);
        if(closing)return;
        ApplyBounds();
        var view = web.CoreWebView2;
        view.ProcessFailed+=(_,e)=>{
            var reason=e.ProcessFailedKind.ToString();
            _=Task.Run(()=>Note("WebView2 "+reason));
        };
        view.SetVirtualHostNameToFolderMapping("haas.localhost",site,CoreWebView2HostResourceAccessKind.DenyCors);
        view.Settings.AreDevToolsEnabled=false;
        view.Settings.AreDefaultContextMenusEnabled=false;
        view.Settings.IsStatusBarEnabled=false;
        view.Settings.IsPasswordAutosaveEnabled=false;
        view.Settings.IsGeneralAutofillEnabled=false;
        view.Settings.IsZoomControlEnabled=false;
        view.Settings.IsSwipeNavigationEnabled=false;
        view.NavigationStarting += (_,e)=>e.Cancel=e.Uri!=Origin+"index.html";
        view.NewWindowRequested += (_,e)=>e.Handled=true;
        view.PermissionRequested += (_,e)=>e.State=CoreWebView2PermissionState.Deny;
        view.DownloadStarting += (_,e)=>e.Cancel=true;
        view.NavigationCompleted += (_,e)=>{if(e.IsSuccess)ApplyTitleBarInsets();};
        view.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
        view.WebResourceRequested += (_,e)=>{
            if(!e.Request.Uri.StartsWith(Origin,StringComparison.Ordinal))
                e.Response=env.CreateWebResourceResponse(null,403,"Offline","");
        };
        var enc=new UTF8Encoding(false);
        var psi = new ProcessStartInfo(Path.Combine(root,"desktop","runtime","python.exe")) {
            WorkingDirectory=root, UseShellExecute=false, CreateNoWindow=true,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            StandardInputEncoding=enc,StandardOutputEncoding=enc,StandardErrorEncoding=enc
        };
        foreach(var a in new[]{"-B","-u","-X","utf8",Path.Combine(root,"desktop","engine","main.py"),profile})
            psi.ArgumentList.Add(a);
        worker.StartInfo=psi;
        worker.EnableRaisingEvents=true;
        worker.Exited+=(_,_)=>{
            if(!closing && IsHandleCreated) BeginInvoke(()=> {
                if (closing) return;
                MessageBox.Show(this,"本地任务服务已退出。请检查发行包完整性并重新启动。","Haas-ASMR");
                Close();
            });
        };
        worker.OutputDataReceived+=(_,e)=>{
            if(e.Data is not string data || closing || !IsHandleCreated) return;
            BeginInvoke(()=> {
                if(closing)return;
                using var msg=JsonDocument.Parse(data);
                if(msg.RootElement.TryGetProperty("busy",out var b)) busy=b.GetBoolean();
                view.PostWebMessageAsJson(data);
            });
        };
        worker.ErrorDataReceived+=(_,_)=>{};
        started=worker.Start();
        worker.BeginOutputReadLine();
        worker.BeginErrorReadLine();
        _=Task.Run(WriteCommands);
        view.WebMessageReceived+=Receive;
        web.Source=new Uri(Origin+"index.html");
    }

    async Task WriteCommands()
    {
        try{
            using var input=worker.StandardInput;
            await foreach(var command in commands.Reader.ReadAllAsync()){
                await input.WriteLineAsync(command);
                await input.FlushAsync();
            }
        }catch(Exception ex) when(ex is IOException or InvalidOperationException){
            if(!closing)Note("worker pipe closed");
        }
    }
    void Send(object o){
        if(!closing)commands.Writer.TryWrite(JsonSerializer.Serialize(o));
    }
    void Scan(string[] files){
        Post(new{type="scan",delta=1});
        Send(new{cmd="scan",paths=files});
    }
    void Receive(object? sender, CoreWebView2WebMessageReceivedEventArgs e)
    {
        if(closing || e.Source!=Origin+"index.html")return;
        try{
            using var doc=JsonDocument.Parse(e.WebMessageAsJson);
            var msg=doc.RootElement;
            var cmd=msg.GetProperty("cmd").GetString();
            switch(cmd){
                case "hello":
                    Send(new {cmd="hello"});
                    if(paths.Length>0)Scan(paths);
                    break;
                case "drop":
                    activity="drop-paths";
                    var items=e.AdditionalObjects.OfType<CoreWebView2File>().Select(x=>x.Path).ToArray();
                    activity="idle";
                    if(items.Length==0)throw new Exception("未获取原始路径，请使用选择文件夹。");
                    Scan(items);break;
                case "windowTheme":
                    darkTheme=msg.GetProperty("dark").GetBoolean();
                    ApplyTitleBarTheme();
                    break;
                case "choose":
                case "open":
                    // Run modal Windows dialogs after the WebView callback has returned.
                    var request=msg.Clone();
                    BeginInvoke(()=>OpenNative(request));
                    break;
                default: Send(msg);break;
            }
        }catch(Exception ex){activity="idle";Post(new{type="error",message=ex.Message});}
    }
    void OpenNative(JsonElement msg){
        if(closing || opening)return;
        opening=true;
        activity="picker";
        try{
            switch(msg.GetProperty("cmd").GetString()){
                case "choose":{
                    string field=msg.GetProperty("field").GetString()!;
                    if(field is "folder" or "target" or "library" or "mapped" or "scriptFolder"){
                        using var picker=new FolderBrowserDialog{UseDescriptionForTitle=true,Description=field=="scriptFolder"?"选择整部作品的台本文件夹":"选择目录"};
                        if(picker.ShowDialog(this)!=DialogResult.OK)return;
                        if(field=="folder")Scan(new[]{picker.SelectedPath});
                        else if(field=="scriptFolder")Send(new{cmd="scriptFolder",id=msg.GetProperty("id").GetString(),path=picker.SelectedPath});
                        else Post(new{type="chosen",field,path=picker.SelectedPath});
                    }else{
                        using var picker=new OpenFileDialog{Multiselect=field=="files",Filter=field switch{
                            "rule"=>"Markdown|*.md","script"=>"台本|*.txt;*.pdf",_=>"音声或日语字幕|*.wav;*.flac;*.mp3;*.m4a;*.aac;*.ogg;*.mp4;*.mkv;*.wma;*.webm;*.mov;*.avi;*.flv;*.wmv;*.vtt|所有文件|*.*"}};
                        if(picker.ShowDialog(this)!=DialogResult.OK)return;
                        if(field=="files")Scan(picker.FileNames);
                        else if(field=="rule"){
                            if(new FileInfo(picker.FileName).Length>120000)throw new Exception("规则文件过大。");
                            Post(new{type="chosen",field,text=File.ReadAllText(picker.FileName,Encoding.UTF8)});
                        }else Send(new{cmd="script",id=msg.GetProperty("id").GetString(),track=msg.GetProperty("track").GetInt32(),path=picker.FileName});
                    }
                    break;
                }
                case "open":{
                    var dir=Path.GetFullPath(msg.GetProperty("path").GetString()!);
                    if(!Directory.Exists(dir))throw new Exception("目录不存在");
                    Process.Start(new ProcessStartInfo(dir){UseShellExecute=true});break;
                }
            }
        }catch(Exception ex){Post(new{type="error",message=ex.Message});}
        finally{opening=false;activity="idle";}
    }
    void Post(object obj)=>web.CoreWebView2.PostWebMessageAsJson(JsonSerializer.Serialize(obj));
    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if(busy && !worker.HasExited && e.CloseReason==CloseReason.UserClosing &&
           MessageBox.Show(this,"退出将中断当前处理。重新打开后可从任务队列恢复。","退出 Haas-ASMR？",
           MessageBoxButtons.OKCancel,MessageBoxIcon.Question)!=DialogResult.OK){e.Cancel=true;return;}
        closing=true;
        frame.Dispose();
        heartbeat.Dispose();
        watchdog?.Dispose();
        commands.Writer.TryComplete();
        if(started && !worker.HasExited){
            try {
                if(busy) worker.Kill(entireProcessTree:true);
                if(!worker.WaitForExit(1200))worker.Kill(entireProcessTree:true);
            } catch(InvalidOperationException) { /* Exited while closing. */ }
        }
        worker.Dispose();
        base.OnFormClosing(e);
    }
}
