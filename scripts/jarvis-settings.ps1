# Compatibility name: the command is now iris-settings.ps1 (the 2026-12 rename). Old notes and shortcuts keep working.
& (Join-Path $PSScriptRoot 'iris-settings.ps1') @args
exit $LASTEXITCODE
