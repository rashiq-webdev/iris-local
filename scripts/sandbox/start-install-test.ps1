param(
    [string]$Python = (Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\venv\Scripts\python.exe'),
    [ValidateRange(1, 1440)]
    [int]$TimeoutMinutes = 30
)
$ErrorActionPreference = 'Stop'

$sandbox = Join-Path $env:SystemRoot 'System32\WindowsSandbox.exe'
$feature = Get-CimInstance -ClassName Win32_OptionalFeature `
    -Filter "Name = 'Containers-DisposableClientVM'"
if ($feature.InstallState -ne 1 -or -not (Test-Path -LiteralPath $sandbox -PathType Leaf)) {
    throw 'Windows Sandbox is unavailable. If this PC supports it, the owner can enable Windows Sandbox in Windows Features as an administrator and restart.'
}

$run = Join-Path $env:TEMP ("jarvis-install-test-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $run | Out-Null
$run = (Resolve-Path -LiteralPath $run).ProviderPath
$payload = Join-Path $run 'payload'
$results = Join-Path $run 'results'
New-Item -ItemType Directory -Path $results | Out-Null
Write-Host "Run folder $run"

$stage = Join-Path (Split-Path -Parent $PSScriptRoot) 'stage_payload.py'
$hostPython = (Get-Command -Name $Python -CommandType Application | Select-Object -First 1).Source
& $hostPython $stage $payload
if ($LASTEXITCODE -ne 0) { throw "Payload staging failed (exit $LASTEXITCODE)." }

$runnerDirectory = Join-Path $payload 'scripts\sandbox'
New-Item -ItemType Directory -Path $runnerDirectory | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'run-install-test.ps1') -Destination $runnerDirectory

$config = Join-Path $run 'jarvis-install-test.wsb'
[xml]$template = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'jarvis-install-test.wsb') -Raw
foreach ($mapping in $template.Configuration.MappedFolders.MappedFolder) {
    switch ($mapping.HostFolder) {
        '__PAYLOAD__' { $mapping.HostFolder = $payload }
        '__RESULTS__' { $mapping.HostFolder = $results }
    }
}
$template.Save($config)
Start-Process -FilePath $sandbox -ArgumentList ('"{0}"' -f $config)

$summary = Join-Path $results 'summary.json'
$timer = [Diagnostics.Stopwatch]::StartNew()
while (-not (Test-Path -LiteralPath $summary -PathType Leaf)) {
    if ($timer.Elapsed.TotalMinutes -ge $TimeoutMinutes) {
        throw "No summary after $TimeoutMinutes minute(s). Check the Sandbox window and $results."
    }
    Start-Sleep -Seconds 2
}
$json = Get-Content -LiteralPath $summary -Encoding UTF8 -Raw
Write-Output $json
$report = ConvertFrom-Json -InputObject $json
if ($report.passed -ne $true) { exit 1 }
