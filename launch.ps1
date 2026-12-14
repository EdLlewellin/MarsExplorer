$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Missing project environment. Follow the setup instructions in README.md.'
}
& $python -m marsexplorer @args
exit $LASTEXITCODE
