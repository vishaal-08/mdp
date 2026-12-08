[CmdletBinding()]
param([switch]$NoStart)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = (Get-Location).Path
$project = Join-Path $root 'mdp'
$tools = Join-Path $root '.mdp-tools'
$stage = Join-Path $tools ('mdp-setup-' + [guid]::NewGuid())
[void](New-Item -ItemType Directory -Path $stage, $tools -Force)

function Receive-Source($Uri, $Destination, $Marker) {
    if (Test-Path -LiteralPath $Destination) {
        if (-not (Test-Path -LiteralPath (Join-Path $Destination $Marker) -PathType Leaf)) {
            throw "The folder '$Destination' already exists and is not a complete MDP checkout. Run setup in a new folder."
        }
        return
    }
    $name = [guid]::NewGuid().ToString()
    $archive = Join-Path $stage "$name.zip"
    $expanded = Join-Path $stage $name
    Invoke-WebRequest -UseBasicParsing -Uri $Uri -OutFile $archive
    Expand-Archive -LiteralPath $archive -DestinationPath $expanded
    $source = @(Get-ChildItem -LiteralPath $expanded -Directory)
    if ($source.Count -ne 1 -or -not (Test-Path -LiteralPath (Join-Path $source[0].FullName $Marker) -PathType Leaf)) {
        throw "The download at $Uri did not contain the expected files."
    }
    Move-Item -LiteralPath $source[0].FullName -Destination $Destination
}

function Invoke-Uv {
    & $uv @args
    if ($LASTEXITCODE -ne 0) {
        throw "Python setup failed (uv exit code $LASTEXITCODE). Rerun from the same folder to reuse cached downloads."
    }
}

try {
    Write-Host 'Downloading MDP and the separate ML checkout...'
    Receive-Source 'https://codeload.github.com/vishaal-08/mdp/zip/refs/heads/main' $project 'scripts/run_stack.py'
    Receive-Source 'https://codeload.github.com/kshitij-glitch/stress-ml-pipeline/zip/67e42265f3991768b58044d439fbffd69510bccf' (Join-Path $project 'ml') 'src/api.py'

    $uv = Join-Path $tools 'uv.exe'
    if (-not (Test-Path -LiteralPath $uv -PathType Leaf)) {
        $architecture = $env:PROCESSOR_ARCHITEW6432
        if (-not $architecture) { $architecture = $env:PROCESSOR_ARCHITECTURE }
        # Use x64 Python wheels for the tested ML artifact, including on Windows 11 ARM with x64 emulation.
        if ($architecture -notin @('AMD64', 'ARM64')) {
            throw 'This installer requires 64-bit Windows.'
        }
        $uvArchive = Join-Path $stage 'uv.zip'
        $uvFolder = Join-Path $stage 'uv'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-pc-windows-msvc.zip' -OutFile $uvArchive
        if ((Get-FileHash -LiteralPath $uvArchive -Algorithm SHA256).Hash -ne 'b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a') {
            throw 'The Python installer checksum did not match. Rerun setup to retry the download.'
        }
        Expand-Archive -LiteralPath $uvArchive -DestinationPath $uvFolder
        $binary = Get-ChildItem -LiteralPath $uvFolder -Recurse -Filter 'uv.exe' -File | Select-Object -First 1
        if (-not $binary) { throw 'The uv download did not contain uv.exe.' }
        Copy-Item -LiteralPath $binary.FullName -Destination $uv
    }

    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools 'python'
    $env:UV_CACHE_DIR = Join-Path $tools 'cache'
    # Give large wheels such as PyArrow time to download on slower connections.
    if (-not $env:UV_HTTP_TIMEOUT) { $env:UV_HTTP_TIMEOUT = '180' }
    if (-not $env:UV_HTTP_RETRIES) { $env:UV_HTTP_RETRIES = '6' }
    if (-not $env:UV_CONCURRENT_DOWNLOADS) { $env:UV_CONCURRENT_DOWNLOADS = '3' }
    Write-Host 'Setting up Python 3.11 and installing dependencies...'
    Invoke-Uv python install 3.11 --no-bin
    $appEnv = Join-Path $project '.venv'
    $mlEnv = Join-Path $project 'ml/.venv'
    foreach ($environment in @($appEnv, $mlEnv)) {
        if (-not (Test-Path -LiteralPath (Join-Path $environment 'Scripts/python.exe') -PathType Leaf)) {
            Invoke-Uv venv --managed-python --python 3.11 $environment
        }
    }
    Invoke-Uv pip install --python (Join-Path $appEnv 'Scripts/python.exe') -r (Join-Path $project 'backend/requirements.txt') -r (Join-Path $project 'dashboard/requirements.txt')
    Invoke-Uv pip install --python (Join-Path $mlEnv 'Scripts/python.exe') -r (Join-Path $project 'scripts/windows/ml-runtime.txt')

    $updater = Join-Path $project 'scripts/windows/update.ps1'
    if (Test-Path -LiteralPath $updater -PathType Leaf) {
        & $updater -Local
    } else {
        $updater = Join-Path $stage 'update.ps1'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/vishaal-08/mdp/main/scripts/windows/update.ps1' -OutFile $updater
        & $updater
    }
    $launcher = Join-Path $root 'Start-MDP.cmd'
}
finally {
    Remove-Item -LiteralPath $stage -Recurse -Force
}

if (-not $NoStart) {
    & $launcher
    exit $LASTEXITCODE
}
