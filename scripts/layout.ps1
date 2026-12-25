$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$asm=[Reflection.Assembly]::LoadFile("$pwd\bin\Haas.exe")
$t=$asm.GetType('Haas')
$flags=[Reflection.BindingFlags]'NonPublic,Static'
$cfg=[Activator]::CreateInstance($asm.GetType('Haas+Options'))
$cfg.max_lines=2;$cfg.max_chars_per_line=22;$cfg.max_cue_ms=8000;$cfg.pause_ms=600
$t.GetField('cfg',$flags).SetValue($null,$cfg)
$anchor=$asm.GetType('Haas+Anchor')
$list=[Collections.Generic.List[int]].GetGenericTypeDefinition().MakeGenericType($anchor)
$all=[Activator]::CreateInstance($list)
$i=0
foreach($s in @('こんにちは&<ここ>😀。','はい。','はい。')+@('繰り返しの言葉、')*12){
 $e=[Activator]::CreateInstance($anchor);$e.t=3600240+400*$i;$e.s=$s;$all.Add($e);$i++
}
$c=$t.GetMethod('Layout',$flags).Invoke($null,@($all,[long]3610000))
foreach($fmt in 'lrc','vtt','srt','txt'){
 $str=$t.GetMethod('Render',$flags).Invoke($null,@($c,$fmt))
 if($fmt -eq 'lrc' -and !$str.StartsWith('[60:00.00]')){throw 'hour LRC'}
 if($fmt -eq 'vtt' -and !$str.Contains('&amp;&lt;ここ&gt;')){throw 'escape'}
 if($fmt -eq 'srt' -and !$str.Contains('01:00:00,000')){throw 'hour SRT'}
 if($fmt -eq 'txt' -and $str -cne ($all.s -join '')){throw 'text'}
 [IO.File]::WriteAllText("$pwd\tests\format.$fmt",$str,[Text.UTF8Encoding]::new($false))
 "PASS $fmt"
}

