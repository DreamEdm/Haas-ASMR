$ErrorActionPreference='Stop'
Push-Location -LiteralPath "$PSScriptRoot\.."
try {
 $files=@(Get-ChildItem bin -File)
 if(Test-Path bin\HaasFusion){$files+=@(Get-ChildItem bin\HaasFusion -Recurse -File)}
 $files | Sort-Object FullName | ForEach-Object {"$((Get-FileHash -LiteralPath $_.FullName).Hash)  $([IO.Path]::GetRelativePath($pwd.Path,$_.FullName))"} | Set-Content licenses\sha256.txt
}finally{Pop-Location}

