[CmdletBinding()]
param(
    [switch]$Demo,
    [switch]$NoBrowser,
    [switch]$ShowDeviceToken
)

$ErrorActionPreference = 'Stop'
$project = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$python = Join-Path $project '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The MDP Python environment is missing. Run the Windows installer first.'
}

$launchArgs = @((Join-Path $project 'scripts/run_stack.py'))
if ($VerbosePreference -eq 'Continue') { $launchArgs += '--verbose' }
if ($Demo) { $launchArgs += '--demo' }
if ($NoBrowser) { $launchArgs += '--no-browser' }
if ($ShowDeviceToken) { $launchArgs += '--show-device-token' }

Write-Verbose 'Opening the MDP service logs. Press Ctrl+C to stop the stack.'
& $python @launchArgs
if ($LASTEXITCODE -ne 0) {
    Write-Warning "MDP exited with code $LASTEXITCODE. Check the messages above."
}
