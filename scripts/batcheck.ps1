param([string]$pattern='*.bat')
$ErrorActionPreference='Stop'
Set-Location -LiteralPath "$PSScriptRoot\.."
$index=0
foreach($bat in Get-ChildItem -Filter $pattern){
 if($bat.Name -eq "运行环境检测.bat"){continue}
 $index++
 $stem="声　音 (A)&^!%abc%,=$index-"+[guid]::NewGuid().ToString("N").Substring(0,4)
 $target="$pwd\tests\$stem.wav"
 Copy-Item tests\short.wav -Destination $target
 $si=[Diagnostics.ProcessStartInfo]::new()
 $si.FileName=$env:ComSpec
 $si.Arguments='/d /c ""'+$bat.FullName+'" "'+$target+'""'
 $si.WorkingDirectory=$env:TEMP
 $si.UseShellExecute=$false
 $si.CreateNoWindow=$true
 $si.RedirectStandardInput=$true
 $si.RedirectStandardOutput=$true
 $si.StandardOutputEncoding=[Text.Encoding]::UTF8
 $si.EnvironmentVariables['PATH']="$env:windir\System32;$env:windir"
 $p=[Diagnostics.Process]::Start($si)
 $p.StandardInput.WriteLine()
 $p.StandardInput.Close()
 $p.StandardOutput.ReadToEnd()
 $p.WaitForExit()
 $out=if($bat.Name -match '输出'){"$pwd\输出"}else{"$pwd\tests"}
 $expected=if($bat.Name -match 'GPU'){@('vtt')}else{@('srt','lrc','vtt')}; foreach($fmt in $expected){
 if(!(Test-Path -LiteralPath "$out\$stem.$fmt")){throw "Missing $out\$stem.$fmt"}
 }
 "PASS $($bat.Name)"
 if($out -eq "$pwd\输出"){
 $expected=if($bat.Name -match 'GPU'){@('vtt')}else{@('srt','lrc','vtt')}; foreach($fmt in $expected){Move-Item -LiteralPath "$out\$stem.$fmt" -Destination "$pwd\tests"}
 }
}
