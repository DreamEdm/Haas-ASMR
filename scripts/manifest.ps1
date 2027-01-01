$ErrorActionPreference='Stop'
Push-Location -LiteralPath "$PSScriptRoot\.."
try {
 $files=Get-ChildItem bin -File | Where-Object {
  $_.Name -in 'Haas.exe.config','Haas-DesktopWorker.exe.config' -or
  $_.Name -in 'Haas.exe','Haas-DesktopWorker.exe','haas-cpu.exe','haas-vulkan.exe','ffmpeg.exe','ffprobe.exe' -or
  $_.Name -match '^(concrt140|msvcp140(_1|_2|_atomic_wait|_codecvt_ids)?|vccorlib140|vcomp140|vcruntime140(_1)?)\.dll$'
 }
 $files | Sort-Object FullName | ForEach-Object {"$((Get-FileHash -LiteralPath $_.FullName).Hash)  $([IO.Path]::GetRelativePath($pwd.Path,$_.FullName))"} | Set-Content licenses\sha256.txt
}finally{Pop-Location}

