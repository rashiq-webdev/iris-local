# Compatibility name: the command is now iris.ps1 (the 2026-12 rename). Old notes and shortcuts keep working.
& (Join-Path $PSScriptRoot 'iris.ps1') @args
exit $LASTEXITCODE
