param([string]$Python="python")
$ErrorActionPreference="Stop"
Push-Location -LiteralPath "$PSScriptRoot\.."
try {
 $build=Join-Path $env:TEMP ("haas-fusion-"+[guid]::NewGuid().ToString('N'))
 New-Item -ItemType Directory -Path $build | Out-Null
 & $Python -m PyInstaller --clean --noconfirm --onedir --name HaasFusion --distpath $build --specpath $build --workpath "$build\work" --collect-all rapidfuzz --collect-all _soundfile_data --exclude-module tkinter --exclude-module matplotlib (Resolve-Path src\fusion\fusion.py).Path
 if($LASTEXITCODE){throw "build failed"}
 if(Test-Path bin\HaasFusion){throw "Move the previous bin\HaasFusion to backup first. Build saved at $build"}
 Copy-Item -LiteralPath "$build\HaasFusion" -Destination bin -Recurse
 "Build directory $build"
}finally{Pop-Location}
