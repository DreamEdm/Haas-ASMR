param([string]$BuildDir=(Join-Path ([IO.Path]::GetTempPath()) ('haas-'+[guid]::NewGuid().ToString('N'))),[string]$VSRoot,[string]$NinjaDir)
$BuildDir=[IO.Path]::GetFullPath($BuildDir,$PWD.Path)
if(Test-Path -LiteralPath $BuildDir){throw 'Use a new build directory'}
$ErrorActionPreference='Stop'
Set-Location -LiteralPath "$PSScriptRoot\.."
foreach($dir in 'logs','tests','bin'){[void][IO.Directory]::CreateDirectory((Join-Path $PWD $dir))}
if(!$VSRoot){
 $finder=Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
 $VSRoot= & $finder -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
}
if(!$VSRoot){throw 'Set -VSRoot to your Visual Studio tools installation'}
if(!$NinjaDir){$NinjaDir=Join-Path $VSRoot 'Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja'}
$env:PATH="$NinjaDir;$env:PATH"
$vc=Join-Path $VSRoot 'VC\Auxiliary\Build\vcvars64.bat'
$vars= & $env:ComSpec /d /c ('call "'+$vc+'" >nul && set')
if($LASTEXITCODE){throw 'Cannot initialize MSVC'}
foreach($line in $vars){if($line -match '^([^=]+)=(.*)$'){[Environment]::SetEnvironmentVariable($Matches[1],$Matches[2],'Process')}}
$env:CC='cl'
$env:CXX='cl'
if((git -C upstream/Haas-ASR rev-parse HEAD) -ne 'e8764a8b01a3db66b1260eb43b424c3a3536828a'){throw 'commit mismatch'}
$b=$BuildDir
New-Item -ItemType Directory $b -Force|Out-Null
Copy-Item upstream\Haas-ASR\ondevice\gguf $b -Recurse -Force
.\scripts\release.ps1
$ggml="$b\build\_deps\ggml-src"
$b="$b\cpu"
New-Item -ItemType Directory $b -Force|Out-Null
Copy-Item upstream\Haas-ASR\ondevice\gguf $b -Recurse -Force
.\scripts\cpu.ps1
$b=Join-Path $BuildDir 'vulkan'
New-Item -ItemType Directory $b -Force|Out-Null
Copy-Item upstream\Haas-ASR\ondevice\gguf $b -Recurse -Force
.\scripts\cpu.ps1 -Vulkan
.\scripts\compile.ps1
.\scripts\compile.ps1 -Desktop
