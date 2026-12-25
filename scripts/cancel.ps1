$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$d=Join-Path $pwd ("tests\interrupt-"+[guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -Type Directory "$d\tmp" | Out-Null
Copy-Item tests\sample.wav "$d\test.wav"
Copy-Item tests\cpu\sample.vtt "$d\test.vtt"
$before=(Get-FileHash "$d\test.vtt").Hash
$wav=(Get-FileHash "$d\test.wav").Hash
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public class ConsoleTest {
 [DllImport("kernel32.dll")]public static extern bool AllocConsole();
 [DllImport("kernel32.dll")]public static extern bool FreeConsole();
 [DllImport("kernel32.dll")]public static extern bool SetConsoleCtrlHandler(IntPtr h,bool ignore);
 [DllImport("kernel32.dll")]public static extern bool GenerateConsoleCtrlEvent(uint e,uint group);
 [DllImport("kernel32.dll")]public static extern uint GetConsoleProcessList(uint[] ids,uint count);
}
'@
[ConsoleTest]::FreeConsole()|Out-Null
if(![ConsoleTest]::AllocConsole()){throw 'no isolated console'}
$env:TEMP="$d\tmp";$env:TMP=$env:TEMP
$si=[Diagnostics.ProcessStartInfo]::new("$pwd\bin\Haas.exe","--cpu "+[char]34+"$d\test.wav"+[char]34)
$si.RedirectStandardOutput=$true;$si.UseShellExecute=$false
$p=[Diagnostics.Process]::Start($si)
[ConsoleTest]::SetConsoleCtrlHandler([IntPtr]::Zero,$true)|Out-Null
do{$line=$p.StandardOutput.ReadLine()}while($line -and $line -notmatch 'READY CPU')
$ids=[uint[]]::new(20)
$count=[ConsoleTest]::GetConsoleProcessList($ids,20)
if($count -ne 2 -or $ids -notcontains $p.Id -or $ids -notcontains $PID){throw "console not isolated $count"}
if(![ConsoleTest]::GenerateConsoleCtrlEvent(0,0)){throw 'CTRL_C failed'}
if(!$p.WaitForExit(12000)){throw 'timeout'}
if(!$p.ExitCode -or (Test-Path "$d\test.srt") -or (Get-ChildItem "$d\tmp" -Force) -or (Get-FileHash "$d\test.vtt").Hash -ne $before -or (Get-FileHash "$d\test.wav").Hash -ne $wav){throw 'interrupt check failed'}
"PASS isolated Ctrl+C, exit=$($p.ExitCode), source and VTT preserved, no temporary files" | Set-Content "$pwd\logs\cancel.log"
