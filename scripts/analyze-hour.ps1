$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$trace=Get-ChildItem logs\*.jsonl | Where-Object {$_.Name -notlike '*.cues.*' -and (Get-Content $_ -First 1) -like '*hour.wav*'} | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$rows=Get-Content $trace.FullName | ForEach-Object {ConvertFrom-Json $_}
$blocks=@($rows | Where-Object {$_.f})
$end=0
foreach($b in $blocks){if($b.start -ne $end){throw 'sample discontinuity'};$end=$b.end}
if($end -ne 3672*16000){throw "end $end"}
"continuous blocks=$($blocks.Count) samples=$end"
$dups=($rows|Where-Object {$null -ne $_.sample}|Group-Object sample | Where-Object Count -gt 1).Count
"same-frame groups=$dups"
$ref=Get-Content tests\labels.txt
$actual=foreach($line in Get-Content tests\hour.lrc){
 if($line -match '^\[(\d+):(\d+).(\d+)\](.*)$'){
 [pscustomobject]@{t=[int]$Matches[1]*60000+[int]$Matches[2]*1000+[int]$Matches[3]*10;txt=$Matches[4]}
 }}
$labels=Get-Content tests\vulkan\sample.lrc
$errorList=foreach($j in 0..50){foreach($i in 0..9){
 $refMs=72000*$j+1000*[double]$ref[$i].Split(' ')[0]
 $best=$actual | Where-Object {[Math]::Abs($_.t-$refMs) -lt 1800} | Sort-Object {[Math]::Abs($_.t-$refMs)} | Select-Object -First 1
 [pscustomobject]@{index=$j*10+$i;expected=$refMs;difference=if($best){$best.t-$refMs}else{$null};same=($best.txt -ceq ($labels[$i] -replace '^\[[^]]+\]',''));text=$best.txt}
}}
$errorList | Export-Csv logs\hour-timing.csv -NoTypeInformation
$errs=@($errorList | Where-Object {$null -ne $_.difference} | ForEach-Object {[Math]::Abs($_.difference)} | Sort-Object)
"cues=$($actual.Count) matched=$($errs.Count) median=$($errs[[int]($errs.Count/2)]) max=$($errs[-1]) identical=$(@($errorList|Where-Object same).Count)"
$errorList[0,4,254,504,509] | Format-Table
$m=Import-Csv logs\memory.csv
foreach($key in 'workerWSMiB','hostWSMiB','gpuTotalMiB','gpuUtil'){"$key first=$($m[0].$key) max=$(($m.$key|Measure-Object -Maximum).Maximum)"}
