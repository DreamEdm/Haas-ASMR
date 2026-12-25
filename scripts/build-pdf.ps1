#requires -Version 7.2
param([Parameter(Mandatory)][string]$Cache,[switch]$Offline)
$ErrorActionPreference='Stop'
$runtime=Join-Path $PSScriptRoot '../desktop/runtime'
$deps=Join-Path $runtime 'pdf_deps'
foreach($line in Get-Content -LiteralPath "$PSScriptRoot/pdf-wheels.txt"){
    $hash,$file=$line.Split(' ')
    $path=Join-Path $Cache $file
    if(!(Test-Path -LiteralPath $path)){
        if($Offline){throw "Cache missing $file"}
        $name,$version=$file.Split('-')[0,1]
        $info=Invoke-RestMethod "https://pypi.org/pypi/$name/$version/json"
        $url=($info.urls | Where-Object filename -eq $file).url
        if(([uri]$url).Host -ne 'files.pythonhosted.org'){throw "Unexpected host for $file"}
        Invoke-WebRequest -Uri $url -OutFile $path
    }
    if((Get-FileHash -LiteralPath $path).Hash -ne $hash){throw "SHA256 mismatch $file"}
    [IO.Compression.ZipFile]::ExtractToDirectory([IO.Path]::GetFullPath($path,$PWD.Path),$deps,$true)
}
@('python313.zip','.','pdf_deps','../engine','fusion_deps','../../src/fusion') | Set-Content -LiteralPath "$runtime/python313._pth" -Encoding ascii
& "$runtime/python.exe" -B -c "import pypdf, pymupdf, pdfplumber, numpy, onnxruntime, PIL.Image; from fontTools.ttLib import TTFont, newTable; from fontTools.pens.recordingPen import RecordingPen; from fontTools.ttLib.tables.otTables import GSUB; newTable('GSUB').table = GSUB()"
if($LASTEXITCODE){throw 'Desktop PDF runtime check failed'}
