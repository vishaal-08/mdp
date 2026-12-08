[CmdletBinding()]
param([switch]$Local)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = (Get-Location).Path
$project = Join-Path $root 'mdp'
if (-not (Test-Path -LiteralPath (Join-Path $project 'scripts/run_stack.py') -PathType Leaf)) {
    throw 'Open PowerShell in the original install folder, next to Start-MDP.cmd or Install-MDP.ps1.'
}

if (-not $Local) {
    $stage = Join-Path ([System.IO.Path]::GetTempPath()) ('mdp-launcher-update-' + [guid]::NewGuid())
    [void](New-Item -ItemType Directory -Path $stage)
    $files = @('scripts/run_stack.py', 'scripts/windows/start.ps1')
    try {
        foreach ($file in $files) {
            $download = Join-Path $stage ([System.IO.Path]::GetFileName($file))
            Invoke-WebRequest -UseBasicParsing -Uri "https://raw.githubusercontent.com/vishaal-08/mdp/main/$file" -OutFile $download
        }
        foreach ($file in $files) {
            $download = Join-Path $stage ([System.IO.Path]::GetFileName($file))
            Copy-Item -LiteralPath $download -Destination (Join-Path $project $file) -Force
        }
    }
    finally {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}

$launchers = [ordered]@{
    'Start-MDP.cmd' = ''
    'Start-MDP-Demo.cmd' = ' -Demo'
}
foreach ($name in $launchers.Keys) {
    $command = '@echo off' + "`r`n" +
        ('start "MDP" powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -NoExit -File "%~dp0mdp\scripts\windows\start.ps1" -Verbose' +
         $launchers[$name] + ' %*')
    Set-Content -LiteralPath (Join-Path $root $name) -Value $command -Encoding Ascii
}

Write-Host 'Ready. Double-click Start-MDP.cmd for live mode or Start-MDP-Demo.cmd to present with synthetic data.'
