param(
    [Parameter(Mandatory)]
    [string]$ProjectPath,
    [switch]$PrepareOnly
)

$ErrorActionPreference = 'Stop'
$template = Join-Path $PSScriptRoot '../packs/game-studios'
$project = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ProjectPath)
if (!(Test-Path -LiteralPath $project)) {
    New-Item -ItemType Directory -Path $project | Out-Null
}
if (!(Test-Path -LiteralPath $project -PathType Container)) {
    throw 'ProjectPath must point to a directory.'
}
if (!(Test-Path -LiteralPath (Join-Path $project '.islechain-game-studios'))) {
    if (Get-ChildItem -LiteralPath $project -Force | Select-Object -First 1) {
        throw 'Choose a new or empty directory for the Game Studios project.'
    }
    Get-ChildItem -LiteralPath $template -Force | Copy-Item -Destination $project -Recurse -Force
    Set-Content -LiteralPath (Join-Path $project '.islechain-game-studios') -Value 'abc0de79d6ceb0b5d7aa693945849b3937afbe6a'
}
if ($PrepareOnly) {
    Write-Output $project
    return
}
$claude = Get-Command claude -ErrorAction Stop
Push-Location -LiteralPath $project
try {
    & $claude
} finally {
    Pop-Location
}
