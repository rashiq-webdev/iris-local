$ErrorActionPreference = 'Stop'
$payload = 'C:\JarvisInstallTest\payload'
$results = 'C:\JarvisInstallTest\results'
$data = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
$installedScripts = Join-Path $data 'server\scripts'
$powerShell = Join-Path $PSHOME 'powershell.exe'

if ($env:USERNAME -ne 'WDAGUtilityAccount' -or
    $PSScriptRoot -ne (Join-Path $payload 'scripts\sandbox') -or
    -not (Test-Path -LiteralPath $results -PathType Container)) {
    throw 'Run this script through the Windows Sandbox logon command.'
}

function Invoke-TestStep {
    param([string]$Name, [string]$Executable, [string[]]$Arguments)

    Write-Host "== $Name"
    $result = [ordered]@{ name = $Name; status = 'failed'; exitCode = $null; message = $null }
    try {
        if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
            throw "Executable is missing: $Executable"
        }
        # Windows PowerShell 5.1 can turn native stderr into terminating errors under Stop.
        $ErrorActionPreference = 'Continue'
        $LASTEXITCODE = $null
        & $Executable @Arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        $result.exitCode = $LASTEXITCODE
        if ($null -ne $result.exitCode -and $result.exitCode -eq 0) {
            $result.status = 'passed'
        } else {
            $result.message = 'Command failed. See transcript.txt.'
        }
    } catch {
        $result.message = $_.Exception.Message
    }
    if ($result.message) { Write-Host $result.message }
    [pscustomobject]$result
}

$scriptArgs = @('-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File')
$transcript = Join-Path $results 'transcript.txt'
Start-Transcript -LiteralPath $transcript | Out-Null
try {
    $install = Invoke-TestStep -Name install -Executable $powerShell -Arguments (
        $scriptArgs + @((Join-Path $payload 'scripts\install.ps1'), '-DownloadPython', '-NoStart'))
    $check = [pscustomobject]@{
        name = 'check_install'; status = 'skipped'; exitCode = $null; message = 'Install failed.'
    }
    try {
        if ($install.status -eq 'passed') {
            $check = Invoke-TestStep -Name check_install -Executable (Join-Path $data 'venv\Scripts\python.exe') `
                -Arguments @('-I', (Join-Path $installedScripts 'check_install.py'))
        } else {
            Write-Host 'Skipping check_install because install failed.'
        }
    } finally {
        $uninstall = Invoke-TestStep -Name uninstall -Executable $powerShell -Arguments (
            $scriptArgs + @((Join-Path $payload 'scripts\uninstall.ps1'), '-Apply', '-RemoveData', '-NoBackup'))
        if ($uninstall.status -eq 'passed' -and (Test-Path -LiteralPath $data)) {
            $uninstall.status = 'failed'
            $uninstall.message = "Uninstall left the data folder at $data."
            Write-Host $uninstall.message
        }
    }
    $steps = @($install, $check, $uninstall)
    $passed = @($steps | Where-Object { $_.status -ne 'passed' }).Count -eq 0
} finally {
    Stop-Transcript | Out-Null
}
$temporary = Join-Path $results 'summary.json.tmp'
@{ passed = $passed; steps = $steps } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $temporary -Encoding UTF8
Move-Item -LiteralPath $temporary -Destination (Join-Path $results 'summary.json')
