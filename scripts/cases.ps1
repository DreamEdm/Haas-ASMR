# Video generation and rendering tests require a full FFmpeg build on PATH.
$FullFFmpeg=(Get-Command ffmpeg.exe -ErrorAction Stop).Source
$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$d="tests\cases-"+[guid]::NewGuid().ToString("N").Substring(0,6)
New-Item -Type Directory "$d\混合 目录\深层" | Out-Null
$s="$d\混合 目录\深层\日本語　中 (A)&^!%a%,=1"
Copy-Item tests\short.wav "$s.WAV"
Copy-Item tests\cpu\short.vtt "$s.vtt"
$h=(Get-FileHash -LiteralPath "$s.vtt").Hash
Copy-Item tests\short.wav "$d\joint.wav"
& bin\ffmpeg.exe -v error -i tests\short.wav "$d\joint.flac"
& bin\ffmpeg.exe -v error -f lavfi -i anullsrc=r=16000:cl=mono -t 2 "$d\silence.wav"
& $FullFFmpeg -v error -f lavfi -i color=size=160x90:rate=10:duration=6 -c:v mpeg4 "$d\video.mp4"
& $FullFFmpeg -v error -i "$d\video.mp4" -itsoffset 1.5 -i tests\short.wav -map 0:v -map 1:a -c:v copy -ac 2 -c:a pcm_s16le "$d\delay.mkv"
[IO.File]::WriteAllText("$pwd\$d\bad.mp3","bad")
Copy-Item tests\short.wav "$d\conflict.wav"
[IO.File]::WriteAllText("$pwd\$d\conflict.vtt","broken")
& bin\Haas.exe --cpu "$d\混合 目录" "$s.WAV" "$d" "$d\missing.wav" "$d\conflict.vtt"
if(!$LASTEXITCODE -or $h -ne (Get-FileHash -LiteralPath "$s.vtt").Hash -or !(Test-Path -LiteralPath "$s.lrc") -or (Get-Content "$d\conflict.vtt") -ne 'broken' -or (Test-Path "$d\silence.lrc") -or @(Get-ChildItem "$d\joint*.srt").Count -ne 2){throw 'protection'}
Get-Content "$d\delay.lrc"
& bin\Haas.exe --cpu "$s.WAV"
if($LASTEXITCODE -or (Select-String logs\latest.log -Pattern 'READY')){throw 'skip'}
[IO.File]::WriteAllText("$pwd\$d\list.txt","$pwd\$s.WAV")
& bin\Haas.exe --cpu --haas --list "$d\list.txt" --formats lrc
if($LASTEXITCODE -or !(Test-Path -LiteralPath "$s.haas.lrc")){throw 'list'}
"PASS $d"
