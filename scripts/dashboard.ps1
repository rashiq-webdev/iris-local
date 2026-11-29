$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'OpenJarvis project environment is missing.' }
& $python (Join-Path $PSScriptRoot '../dashboard.py') @args
exit $LASTEXITCODE
