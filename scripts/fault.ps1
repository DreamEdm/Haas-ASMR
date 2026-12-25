$ErrorActionPreference='Stop'
Set-Location "$PSScriptRoot\.."
$d=Join-Path $pwd ("tests\异常 日本語 "+[guid]::NewGuid().ToString('N').Substring(0,6))
New-Item -Type Directory "$d\bin","$d\models","$d\ro"|Out-Null
Copy-Item bin\Haas.exe "$d\bin"
Copy-Item config.json $d
foreach($f in "bin\ffprobe.exe","bin\ffmpeg.exe","models\haas-ja-v1.5-f16.gguf"){New-Item -ItemType HardLink -Path "$d\$f" -Target "$pwd\$f"|Out-Null}
Copy-Item tests\short.wav "$d\ro\test.wav"
try{
& "$d\bin\Haas.exe" --vulkan "$d\ro\test.wav"
if(!$LASTEXITCODE -or !(Select-String -LiteralPath "$d\logs\latest.log" -Pattern '缺失运行库')){throw 'missing DLL'}
'PASS missing DLL'
'{}' | Set-Content "$d\config.json"
& "$d\bin\Haas.exe" --cpu "$d\ro\test.wav"
if(!$LASTEXITCODE -or !(Select-String -LiteralPath "$d\logs\latest.log" -Pattern '配置无效')){throw 'invalid config'}
'PASS invalid config'
Copy-Item config.json $d -Force
Copy-Item bin\haas-cpu.exe,bin\v*.dll,bin\ms*.dll "$d\bin"
$acl=Get-Acl -LiteralPath "$d\ro"
$orig=Get-Acl -LiteralPath "$d\ro"
$rule=[Security.AccessControl.FileSystemAccessRule]::new([Security.Principal.WindowsIdentity]::GetCurrent().User,'CreateFiles','Deny')
$acl.AddAccessRule($rule)
try{
Set-Acl -LiteralPath "$d\ro" -AclObject $acl
& "$d\bin\Haas.exe" --cpu "$d\ro\test.wav"
if(!$LASTEXITCODE -or (Test-Path "$d\ro\test.srt")){throw 'readonly'}
'PASS readonly'
}finally{Set-Acl -LiteralPath "$d\ro" -AclObject $orig}
}finally{
foreach($f in "bin\ffprobe.exe","bin\ffmpeg.exe","models\haas-ja-v1.5-f16.gguf"){Remove-Item -LiteralPath "$d\$f"}
}
