param([switch]$Build)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $bundledNode = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin'
    if (Test-Path -LiteralPath $bundledNode) { $env:PATH = "$bundledNode;$env:PATH" }
}
if ($Build -or -not (Test-Path -LiteralPath 'dist\index.html')) {
    $pnpmCommand = Get-Command pnpm -ErrorAction SilentlyContinue
    if ($pnpmCommand) { & $pnpmCommand.Source build:web }
    else {
        $bundledPnpm = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\bin\fallback\pnpm.cmd'
        if (-not (Test-Path -LiteralPath $bundledPnpm)) { throw 'Install Node.js and pnpm, then run pnpm install.' }
        & $bundledPnpm build:web
    }
    if ($LASTEXITCODE -ne 0) { throw 'Web build failed.' }
}
Write-Host 'Frame is opening its doors at http://localhost:8000. Press Ctrl+C to stop.'
$envArgs = @()
if (Test-Path -LiteralPath '.env') { $envArgs = @('--env-file', '.env') }
& uv run @envArgs alembic upgrade head
if ($LASTEXITCODE -ne 0) { throw 'Database migration failed. See README.md for existing databases.' }
& uv run @envArgs uvicorn backend.main:app --host 127.0.0.1 --port 8000
