param([switch]$Desktop)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath "$PSScriptRoot\.."
try {
$csc=Join-Path (Split-Path (Get-Command dotnet.exe).Source) "sdk\$(dotnet --version)\Roslyn\bincore\csc.dll"
$fx="$env:windir\Microsoft.NET\Framework64\v4.0.30319"
$output=if($Desktop){"bin\Haas-DesktopWorker.exe"}else{"bin\Haas.exe"}
dotnet $csc /nologo /optimize+ /platform:x64 /nostdlib /codepage:65001 /out:$output /r:$fx\mscorlib.dll /r:$fx\System.dll /r:$fx\System.Core.dll /r:$fx\System.Web.Extensions.dll src\Haas.cs
if($LASTEXITCODE){throw 'compile failed'}
} finally {Pop-Location}
