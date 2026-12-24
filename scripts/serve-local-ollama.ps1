$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'find-python.ps1')
& (Find-Python311) (Join-Path $PSScriptRoot '../ollama_runtime.py')
exit $LASTEXITCODE
