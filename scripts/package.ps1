param([Parameter(Mandatory)][string]$Destination,[switch]$Source)
$ErrorActionPreference='Stop'
$dest=[IO.Path]::GetFullPath($Destination,$PWD.Path)
$flags=@('-B','-X','utf8',"$PSScriptRoot/package_release.py",$dest)
if($Source){$flags+='--source'}
& "$PSScriptRoot/../desktop/runtime/python.exe" @flags
if($LASTEXITCODE){throw 'Package creation failed'}
"OK $dest"
