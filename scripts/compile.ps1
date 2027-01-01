param([switch]$Desktop)
$ErrorActionPreference='Stop'
Push-Location -LiteralPath "$PSScriptRoot\.."
try {
$csc=Join-Path (Split-Path (Get-Command dotnet.exe).Source) "sdk\$(dotnet --version)\Roslyn\bincore\csc.dll"
$fx="$env:windir\Microsoft.NET\Framework64\v4.0.30319"
$output=if($Desktop){"bin\Haas-DesktopWorker.exe"}else{"bin\Haas.exe"}
dotnet $csc /nologo /optimize+ /platform:x64 /nostdlib /codepage:65001 /win32manifest:src\Haas.manifest /out:$output /r:$fx\mscorlib.dll /r:$fx\System.dll /r:$fx\System.Core.dll /r:$fx\System.Web.Extensions.dll src\Haas.cs
if($LASTEXITCODE){throw 'compile failed'}
Copy-Item -LiteralPath src\Haas.exe.config -Destination "$output.config" -Force
} finally {Pop-Location}
