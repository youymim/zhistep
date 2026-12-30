# CI workspace only. Install the compiler from a verified archive, without machine-wide setup.
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or -not [Environment]::Is64BitProcess) { throw 'Windows x64 required' }
$Base = Join-Path $env:RUNNER_TEMP 'zhistep-tools'
New-Item -Path $Base -ItemType Directory -Force | Out-Null
function Install-VerifiedArchive([string]$Name, [string[]]$Urls, [string]$Sha256) {
    $File = Join-Path $Base "$Name.archive"
    $Target = Join-Path $Base $Name
    foreach ($Url in $Urls) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $File -MaximumRetryCount 2
            if ((Get-FileHash -LiteralPath $File).Hash -ne $Sha256) { continue }
            & 7z x -y "-o$Target" $File | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "Cannot extract $Name" }
            return
        } catch { Write-Warning "Could not obtain a valid $Name archive from this mirror" }
    }
    throw "Cannot install verified $Name"
}
if (-not (Get-Command 7z -ErrorAction SilentlyContinue)) {
    choco install 7zip --no-progress --yes
    if ($LASTEXITCODE -ne 0) { throw 'Could not install 7-Zip' }
    $env:Path = "C:\Program Files\7-Zip;$env:Path"
}
Install-VerifiedArchive 'nsis' @(
    'https://downloads.sourceforge.net/project/nsis/NSIS%203/3.11/nsis-3.11-setup.exe',
    'https://sourceforge.net/projects/nsis/files/NSIS%203/3.11/nsis-3.11-setup.exe/download',
    'https://master.dl.sourceforge.net/project/nsis/NSIS%203/3.11/nsis-3.11-setup.exe'
) '38d49f8fe09b1c332b01d0940e57b7258f4447733643273a01c59959ad9d3b0a'
$env:Path = "$Base\nsis\Bin;$env:Path"
if (-not (Get-Command magick -ErrorAction SilentlyContinue) -or -not ((magick -version) -match 'ImageMagick 7\.')) {
    Install-VerifiedArchive 'magick' @(
        'https://github.com/ImageMagick/ImageMagick/releases/download/7.1.2-39/ImageMagick-7.1.2-39-portable-Q16-x64.7z'
    ) '8b84337dbd326ee28c691b53e184c6014c7ec9b977c8001b82d34a0136ffcf4e'
    $Magick = Get-ChildItem -LiteralPath (Join-Path $Base 'magick') -Recurse -Filter 'magick.exe' | Select-Object -First 1
    $env:Path = "$($Magick.DirectoryName);$env:Path"
}
if (-not ((dotnet --list-runtimes) -match '^Microsoft.NETCore.App 8\.')) { throw '.NET 8 missing' }
if (-not ((magick -version) -match 'ImageMagick 7\.')) { throw 'ImageMagick 7 missing' }
if ((makensis /VERSION) -notmatch '^v3\.11\b') { throw 'NSIS 3.11 missing' }
if (-not (Test-Path 'C:\Program Files (x86)\Microsoft\EdgeWebView\Application\*\msedgewebview2.exe')) {
    choco install webview2-runtime --no-progress --yes
    if ($LASTEXITCODE -ne 0) { throw 'WebView2 is required' }
}
foreach ($Tool in '7z', 'magick', 'makensis') {
    (Get-Command $Tool).Source | Split-Path -Parent | Add-Content -LiteralPath $env:GITHUB_PATH
}
dotnet --list-runtimes
magick -version
makensis /VERSION
