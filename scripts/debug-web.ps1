$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    $bundledNode = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin'
    if (-not (Test-Path -LiteralPath "$bundledNode\node.exe")) {
        throw 'Install Node.js 22.12+ and restart the editor.'
    }
    $env:PATH = "$bundledNode;$env:PATH"
}
$env:EXPO_PUBLIC_API_URL = 'http://127.0.0.1:8001'
node node_modules/expo/bin/cli start --localhost --port 8081
