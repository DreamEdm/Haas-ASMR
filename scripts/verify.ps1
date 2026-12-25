param([string]$dev="vulkan")
$ErrorActionPreference="Stop"
Set-Location "$PSScriptRoot\.."
function Read-TimeMs([string]$t) {
 $h,$m,$s,$ms=$t -split '[:,.]'
 return [long]$h*3600000+[int]$m*60000+[int]$s*1000+[int]$ms
}
function Test-Cues([string]$base){
 $s=(Get-Content "$base.srt" -Raw).TrimEnd() -split "\r?\n\r?\n"
 $v=(Get-Content "$base.vtt" -Raw).TrimEnd() -split "\r?\n\r?\n"
 $l=@(Get-Content "$base.lrc")
 if($v[0] -ne 'WEBVTT' -or $s.Count -ne $l.Count -or $s.Count+1 -ne $v.Count){throw "count $base"}
 $prev=0
 for($i=0;$i -lt $s.Count;$i++){
 $a=$s[$i] -split "\r?\n";$b=$v[$i+1] -split "\r?\n"
 if([int]$a[0] -ne $i+1 -or $a[1].Replace(',','.') -ne $b[0]){throw "time $i"}
 $x,$y=$a[1] -split ' --> ';$start=Read-TimeMs $x;$end=Read-TimeMs $y
 if($start -lt $prev -or $start -ge $end){throw "overlap $i"};$prev=$end
 $txt=$a[2..($a.Count-1)] -join ''
 if($l[$i] -notmatch '^\[(\d+):(\d+)\.(\d\d)\](.*)$'){throw "lrc $i"}
 $diff=[Math]::Abs($start-([long]$Matches[1]*60000+[int]$Matches[2]*1000+[int]$Matches[3]*10))
 if($diff -gt 10 -or $txt -cne $Matches[4] -or $txt -cne [Net.WebUtility]::HtmlDecode(($b[1..($b.Count-1)] -join ''))){throw "text $i"}
 [pscustomobject]@{start=$start;end=$end;text=$txt;delta=$diff}
 }
}
if($dev -eq 'hour'){
 $all=@(Test-Cues tests/hour)
 $all.Count; $all | Select-Object -First 2; $all | Select-Object -Last 3
 return
}
$base=@(Get-Content "logs\baseline-$dev.txt")
foreach($n in "short","sample"){
 $p="tests\$dev\$n"
 $raw=($base | Where-Object {$_ -like "*/$n.wav*"}).Split([char]9)[1]
 $c=@(Test-Cues $p)
 if($raw -cne (Get-Content "$p.txt" -Raw) -or $raw -cne ($c.text -join '')){throw "baseline $n"}
 "$dev $n baseline identical, $($c.Count) cues, LRC max $((($c.delta|Measure-Object -Maximum).Maximum)) ms"
}
$labels=Get-Content tests\labels.txt
$errors=foreach($line in $labels){
 $t0,$t1=$line.Split(' ');$t0=[double]$t0*1000;$t1=[double]$t1*1000
 $g=@($c | Where-Object {$_.start -ge $t0-1500 -and $_.start -lt $t1+1000})
 if(!$g.Count){throw "missing $t0"}
 [pscustomobject]@{ref=$t0;startErr=$g[0].start-$t0;endErr=$g[-1].end-$t1;text=$g.text -join ''}
}
$errors | Format-Table
foreach($key in 'startErr','endErr'){
 $v=@($errors.$key | ForEach-Object {[math]::Abs($_)} | Sort-Object)
 "$key median=$(($v[4]+$v[5])/2) maximum=$($v[-1]) ms"
}
