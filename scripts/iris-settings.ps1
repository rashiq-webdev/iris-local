$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup.ps1 first.' }
& $python (Join-Path $PSScriptRoot '../settings.py') @args
exit $LASTEXITCODE
