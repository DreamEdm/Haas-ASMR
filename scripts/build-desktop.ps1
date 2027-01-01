#requires -Version 7.2
param([string]$Cache=(Join-Path ([IO.Path]::GetTempPath()) 'haas-build-cache'),[switch]$Offline)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath (Join-Path $PSScriptRoot '..')
try{
 $Cache=[IO.Path]::GetFullPath($Cache,$PWD.Path)
 foreach($d in @($Cache,'bin','desktop/runtime','licenses/desktop')){[void][IO.Directory]::CreateDirectory([IO.Path]::GetFullPath($d,$PWD.Path))}
 function Get-VerifiedFile($file,$hash,$url){
  $path=Join-Path $Cache $file
  if(!(Test-Path -LiteralPath $path)){
   if($Offline){throw "Cache missing $file"}
   if($file.EndsWith('.whl')){
    $info=Invoke-RestMethod $url
    $url=($info.urls | Where-Object filename -eq $file).url
    if(([uri]$url).Host -ne 'files.pythonhosted.org'){throw 'Unexpected wheel host'}
   }
   Invoke-WebRequest -Uri $url -OutFile $path
  }
  if((Get-FileHash -LiteralPath $path).Hash -ne $hash){throw "SHA256 mismatch $file"}
  $path
 }
 $py=Get-VerifiedFile 'py.zip' '1EC066FB61BA5E8C73E29E048CD07C26850F74585E3A116005135B31B8004890' 'https://www.python.org/ftp/python/3.13.11/python-3.13.11-embed-amd64.zip'
 $pdf=Get-VerifiedFile 'pypdf-6.11.0-py3-none-any.whl' '769394D5756D5B304C9B6BEF88B54B1816B328E7E6FC9254E625529A15ED4AB8' 'https://pypi.org/pypi/pypdf/6.11.0/json'
 $runtime=Join-Path $PWD 'desktop/runtime'
 foreach($archive in @($py,$pdf)){[IO.Compression.ZipFile]::ExtractToDirectory($archive,$runtime,$true)}
 & "$PSScriptRoot/build-pdf.ps1" -Cache $Cache -Offline:$Offline
 & "$PSScriptRoot/build-fusion.ps1" -Cache $Cache -Offline:$Offline
 $flags=@('ci','--prefix','ui','--no-audit','--no-fund')
 if($Offline){$flags+='--offline'}
 & npm.cmd @flags
 if($LASTEXITCODE){throw 'npm ci failed'}
 & npm.cmd run build --prefix ui
 if($LASTEXITCODE){throw 'TypeScript or Vite build failed'}
 & "$PSScriptRoot/compile.ps1" -Desktop
 $flags=@('restore','desktop/host')
 if($Offline){$flags+=@('--source',$Cache)}
 & dotnet @flags
 if($LASTEXITCODE){throw 'Host restore failed'}
 dotnet publish desktop/host -c Release --no-restore -o desktop/host/publish
 if($LASTEXITCODE){throw 'Host build failed'}
 Copy-Item -LiteralPath 'desktop/host/publish/Haas-ASMR.exe' -Destination . -Force
 $nuget=if($env:NUGET_PACKAGES){$env:NUGET_PACKAGES}else{Join-Path $HOME '.nuget/packages'}
 foreach($p in 'react','react-dom','scheduler','@ui-sdk/core','@ui-sdk/react','tailwindcss','lucide-react'){
  Copy-Item -LiteralPath "ui/node_modules/$p/LICENSE" -Destination ("licenses/desktop/"+$p.Replace('/','-')+'.txt') -Force
 }
 foreach($pkg in 'microsoft.windowsdesktop.app.runtime.win-x64/10.0.13','microsoft.netcore.app.runtime.win-x64/10.0.13','microsoft.web.webview2/1.0.3800.47','microsoft.windowsappsdk.foundation/2.7.2','microsoft.windowsappsdk.runtime/2.7.2'){
  foreach($item in Get-ChildItem -LiteralPath (Join-Path $nuget $pkg) -File | Where-Object Name -match '^(LICENSE|NOTICE|THIRD-PARTY-NOTICES)(\.txt)?$'){
   Copy-Item -LiteralPath $item.FullName -Destination ('licenses/desktop/'+$pkg.Replace('/','-')+'-'+$item.Name) -Force
  }
 }
 & ./desktop/runtime/python.exe -B -X utf8 desktop/tests/test_engine.py
 if($LASTEXITCODE){throw 'Desktop tests failed'}
 & ./desktop/runtime/python.exe -B -X utf8 desktop/tests/test_long_paths.py
 if($LASTEXITCODE){throw 'Long path tests failed'}
}finally{Pop-Location}
