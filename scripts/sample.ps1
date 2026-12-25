$pcm=New-Object byte[] (72*32000)
0..9 | ForEach-Object {
 $t=@(1,7,13,20,29,37,44,51,59,67)[$_]
 & .\bin\ffmpeg.exe -loglevel error -y -i tests\$_.mp3 -af 'silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse' -ar 16000 -ac 1 -f s16le tests\voice.raw
 $a=[IO.File]::ReadAllBytes("$pwd\tests\voice.raw")
 $a.CopyTo($pcm,$t*32000)
 "$t $($t+$a.Length/32000)"
} | Set-Content tests\labels.txt
[IO.File]::WriteAllBytes("$pwd\tests\sample.raw",$pcm)
& .\bin\ffmpeg.exe -v error -y -ar 16000 -ac 1 -f s16le -i tests\sample.raw tests\sample.wav -t 4 tests\short.wav
Get-Content tests\labels.txt
