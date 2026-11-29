$ErrorActionPreference = 'Stop'
& py -3.11 (Join-Path $PSScriptRoot '../ollama_runtime.py')
exit $LASTEXITCODE
