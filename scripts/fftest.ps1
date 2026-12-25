$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
foreach($fmt in 'srt','vtt','lrc'){
 $file="tests/cpu/sample.$fmt"
 & bin\ffprobe.exe -v error -count_packets -show_entries stream=codec_name,nb_read_packets -of csv=p=0 $file
 if($LASTEXITCODE){throw $file}
 if($fmt -ne 'lrc'){
 & bin\ffmpeg.exe -v error -f lavfi -i 'color=size=640x360:duration=3:rate=5' -vf "subtitles=$file" -f framemd5 - | Select-String '^0,' | ForEach-Object {($_.Line -split ',')[-1]} | Sort-Object -Unique
 if($LASTEXITCODE){throw $file}
 }
}
