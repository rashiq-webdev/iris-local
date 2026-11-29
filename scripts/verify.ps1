param([switch]$EndToEnd, [switch]$Smoke)
# Unit tests and a live local-model tool call. -EndToEnd adds the 17-case natural-language suite.
# Needs the dedicated Ollama listener (dashboard open, or serve-local-ollama.ps1 running).
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$python = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup.ps1 first.' }
& $python -m compileall -q $project
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m unittest discover -s (Join-Path $project 'tests') -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$output = & (Join-Path $PSScriptRoot 'jarvis.ps1') --json 'What is Claude status?'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$result = $output | ConvertFrom-Json
if (-not ($result.tools | Where-Object { $_.name -eq 'claude_status_check' -and $_.success })) {
    throw 'The orchestrator did not complete the live Claude status tool call.'
}
$output
if ($EndToEnd) {
    & $python (Join-Path $project 'tests/e2e_natural_language.py')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($Smoke) {
    & (Join-Path $PSScriptRoot 'dashboard.ps1') --smoke
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
