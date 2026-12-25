param([Parameter(Mandatory)][string]$Destination,[switch]$Source)
$ErrorActionPreference='Stop'
$dest=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Destination)
if(Test-Path -LiteralPath $dest){throw "目标已存在 $dest"}
$stage=Join-Path ([IO.Path]::GetDirectoryName($dest)) ("Haas-stage-"+[guid]::NewGuid().ToString('N'))
$root=Join-Path $stage 'Haas'
try{
 & "$PSScriptRoot\package.ps1" -Destination $root -Source:$Source
 [IO.Compression.ZipFile]::CreateFromDirectory($root,$dest,[IO.Compression.CompressionLevel]::Fastest,$true,[Text.Encoding]::UTF8)
 Get-FileHash -LiteralPath $dest
}finally{
 if((Test-Path -LiteralPath $stage) -and ((Split-Path $stage -Leaf) -match '^Haas-stage-[a-f0-9]{32}$')){
  Remove-Item -LiteralPath $stage -Recurse -Force
 }
}
