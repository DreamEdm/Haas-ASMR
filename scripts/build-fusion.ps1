#requires -Version 7.2
param([string]$Cache=(Join-Path ([IO.Path]::GetTempPath()) 'haas-build-cache'),[switch]$Offline)
$ErrorActionPreference='Stop'
$runtime=Join-Path $PSScriptRoot '../desktop/runtime'
$deps=Join-Path $runtime 'fusion_deps'
[void][IO.Directory]::CreateDirectory($Cache)
foreach($line in Get-Content -LiteralPath "$PSScriptRoot/fusion-wheels.txt"){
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
& "$runtime/python.exe" -B -X utf8 -c "import fusion, optional_fill"
if($LASTEXITCODE){throw 'Fusion runtime check failed'}
