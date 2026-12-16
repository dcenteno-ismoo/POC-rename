[CmdletBinding()]
param(
    [string] $Compiler = '',
    [string] $Python = 'python',
    [string] $CacheDirectory = (Join-Path $env:LOCALAPPDATA 'DocAgentInstallerCache'),
    [string] $OutputDirectory = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$project = Split-Path -Parent $PSScriptRoot
$dist = $OutputDirectory
if (-not $dist) { $dist = Join-Path $project 'dist' }
$versionFile = Join-Path $project 'docagent\__init__.py'
$version = [regex]::Match((Get-Content -LiteralPath $versionFile -Raw), '__version__\s*=\s*"([0-9.]+)"').Groups[1].Value
if (-not $version) { throw 'Could not read the doc-agent version.' }

if (-not $Compiler) {
    $command = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($command) { $Compiler = $command.Source }
    if (-not $Compiler) {
        $Compiler = @(
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe')
            (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
}
if (-not $Compiler -or -not (Test-Path -LiteralPath $Compiler -PathType Leaf)) {
    throw 'Install the Inno Setup compiler or pass its ISCC.exe path with -Compiler.'
}

New-Item -ItemType Directory -Path $CacheDirectory, $dist -Force | Out-Null
$stage = Join-Path ([System.IO.Path]::GetTempPath()) ('doc-agent-build-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null

function Save-Download([string] $Url, [string] $Destination) {
    & curl.exe --fail --location --silent --show-error --retry 3 --max-time 240 $Url --output $Destination
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $Url" }
}

try {
    $pythonVersion = '3.13.16'
    $pythonZipName = "python-$pythonVersion-embed-amd64.zip"
    $pythonHash = '97DAE5274CC54867065E8D5A3226E48C35017ED332A0FDB0E27D5B5821961297'
    $archive = Join-Path $CacheDirectory $pythonZipName
    if (-not (Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive).Hash -ne $pythonHash) {
        $download = Join-Path $stage $pythonZipName
        Save-Download "https://www.python.org/ftp/python/$pythonVersion/$pythonZipName" $download
        if ((Get-FileHash -LiteralPath $download).Hash -ne $pythonHash) { throw 'Embedded Python SHA-256 mismatch.' }
        Copy-Item -LiteralPath $download -Destination $archive -Force
    }

    $cachedRedist = Join-Path $CacheDirectory 'vc_redist.x64.exe'
    $vcRedist = $cachedRedist
    if (-not (Test-Path -LiteralPath $cachedRedist)) {
        $vcRedist = Join-Path $stage 'download-vc_redist.x64.exe'
        Save-Download 'https://aka.ms/vc14/vc_redist.x64.exe' $vcRedist
    }
    $signature = Get-AuthenticodeSignature -LiteralPath $vcRedist
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch '^CN=Microsoft Corporation,') {
        throw 'Microsoft Visual C++ Redistributable signature verification failed.'
    }
    if ([version](Get-Item -LiteralPath $vcRedist).VersionInfo.ProductVersion -lt [version]'14.44.35211.0') {
        throw 'Microsoft Visual C++ Redistributable 14.44.35211 or newer is required.'
    }
    Copy-Item -LiteralPath $vcRedist -Destination (Join-Path $stage 'vc_redist.x64.exe')
    if ($vcRedist -ne $cachedRedist) { Copy-Item -LiteralPath $vcRedist -Destination $cachedRedist }

    $runtime = Join-Path $stage 'runtime'
    Expand-Archive -LiteralPath $archive -DestinationPath $runtime
    @('python313.zip', '.', '..\app', 'Lib\site-packages') | Set-Content -LiteralPath (Join-Path $runtime 'python313._pth') -Encoding Ascii
    $embedded = Join-Path $runtime 'python.exe'
    $sitePackages = Join-Path $runtime 'Lib\site-packages'
    $requirements = Join-Path $PSScriptRoot 'requirements-windows-x64.txt'
    & $Python -m pip --python $embedded --isolated install --only-binary=:all: --no-compile --disable-pip-version-check --target $sitePackages -r $requirements
    if ($LASTEXITCODE -ne 0) { throw 'Could not install the Windows wheels with pip.' }
    # pip generates command wrappers with the build machine's absolute Python path.
    $wrappers = Join-Path $sitePackages 'bin'
    if (Test-Path -LiteralPath $wrappers -PathType Container) {
        Get-ChildItem -LiteralPath $wrappers -File | ForEach-Object { Remove-Item -LiteralPath $_.FullName }
        Remove-Item -LiteralPath $wrappers
    }

    $app = Join-Path $stage 'app'
    $package = Join-Path $app 'docagent'
    New-Item -ItemType Directory -Path $package | Out-Null
    $source = Join-Path $project 'docagent'
    Get-ChildItem -LiteralPath $source -File -Filter '*.py' | Copy-Item -Destination $package
    Copy-Item -LiteralPath (Join-Path $source 'static') -Destination $package -Recurse
    Copy-Item -LiteralPath (Join-Path $project 'demo-training-samples') -Destination $app -Recurse
    Copy-Item -LiteralPath (Join-Path $project 'reference-rules.json'), (Join-Path $PSScriptRoot 'launch.py'), (Join-Path $PSScriptRoot 'desktop.py'), (Join-Path $PSScriptRoot 'rich.ico'), (Join-Path $PSScriptRoot 'INSTALL.txt') -Destination $app

    & $embedded -B -c 'import cv2, onnxruntime, pymupdf, rapidocr, pillow_heif, sqlite3'
    if ($LASTEXITCODE -ne 0) { throw 'The bundled runtime could not load its native libraries.' }

    & $embedded -B (Join-Path $PSScriptRoot 'verify_desktop.py')
    if ($LASTEXITCODE -ne 0) { throw 'The bundled desktop launcher failed its smoke test.' }

    & $Compiler /Qp "/DPayload=$stage" "/DDistDir=$stage" "/DBuildVersion=$version" (Join-Path $PSScriptRoot 'doc-agent.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup failed to compile the installer.' }

    $installer = Join-Path $dist 'Project-RICH-Setup-x64.exe'
    Copy-Item -LiteralPath (Join-Path $stage 'Project-RICH-Setup-x64.exe') -Destination $installer -Force
    Get-Item -LiteralPath $installer | Select-Object FullName,Length
    Write-Output "SHA-256 $((Get-FileHash -LiteralPath $installer).Hash)"
} finally {
    $tempRoot = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath()).TrimEnd('\')
    $fullStage = [System.IO.Path]::GetFullPath($stage)
    if ((Split-Path -Parent $fullStage) -eq $tempRoot -and (Split-Path -Leaf $fullStage) -match '^doc-agent-build-[0-9a-f]{32}$') {
        Remove-Item -LiteralPath $fullStage -Recurse -Force
    }
}
