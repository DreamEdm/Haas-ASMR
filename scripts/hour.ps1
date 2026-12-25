Set-Location "$PSScriptRoot\.."
if(Test-Path tests\hour.srt){throw 'hour already exists'}
& bin\ffmpeg.exe -n -v error -stream_loop 50 -i tests\sample.wav -c:a pcm_s16le tests\hour.wav
$env:PATH="$env:windir\system32;$env:windir"
$sm="$env:windir\System32\nvidia-smi.exe"
$p=Start-Process -FilePath "$pwd\bin\Haas.exe" -ArgumentList '--vulkan --debug tests\hour.wav' -WindowStyle Hidden -RedirectStandardOutput "$pwd\logs\hour.log" -PassThru
"seconds,gpuTotalMiB,gpuUtil,workerWSMiB,hostWSMiB" | Set-Content logs\memory.csv
$t=[Diagnostics.Stopwatch]::StartNew()
while(!$p.HasExited){
 $gpu=& $sm --query-gpu=memory.used,utilization.gpu --format=csv,noheader,nounits
 $worker=Get-Process haas-vulkan -ErrorAction Ignore|Select-Object -First 1
 "$($t.Elapsed.TotalSeconds),$gpu,$([int]($worker.WorkingSet64/1MB)),$([int]($p.WorkingSet64/1MB))" | Add-Content logs\memory.csv
 Start-Sleep -Milliseconds 500
}
Get-Content logs\hour.log -Tail 10
if(!$p.ExitCode){& .\scripts\verify.ps1 hour}
