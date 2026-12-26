param(
    [ValidateSet('Install','Start','Stop','Enable','Disable','Status','Pin','NewPin','SetPin','AllowLogin','EnableStartup','DisableStartup')]
    [string]$Action = 'Status',
    [string]$Login = '',
    [string]$Pin = ''
)
# Talk to Iris from your phone over your private Tailscale network.
#   Install    Install Tailscale (official winget package; Windows asks for approval), then run 'tailscale up' to sign in.
#   Start      Start the local voice-call server (127.0.0.1:8765 only).
#   Enable     Start the server and publish it to your tailnet with 'tailscale serve' (HTTPS, tailnet only, never Funnel).
#   Disable    Remove the tailnet HTTPS listener this script added, and stop the server.
#   SetPin     Set your own call PIN, 8 to 12 digits (-Pin). Like NewPin, it unpairs every phone and signs out every browser.
#   Status / Pin / NewPin / AllowLogin -Login you@example.com
$ErrorActionPreference = 'Stop'
$again = 'powershell -ExecutionPolicy Bypass -File "{0}"' -f $PSCommandPath   # what to run next: works from any folder
$project = Split-Path $PSScriptRoot
$venv = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts'
$server = Join-Path $project 'voice_call_server.py'
$startupTask = 'Iris-VoiceCallServer'
$legacyTask = 'OpenJarvis-VoiceCallServer'   # the name before the 2026-12 rename

function Get-StartupTask {
    $job = Get-ScheduledTask -TaskName $startupTask -ErrorAction SilentlyContinue
    if ($job -and ($job.Actions.Count -ne 1 -or $job.Actions[0].Arguments -ne ('"{0}"' -f $server))) {
        throw "A scheduled task named $startupTask belongs to another installation."
    }
    return $job
}

function Enable-LoginStart {
    if (-not (Get-StartupTask)) {
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $run = New-ScheduledTaskAction -Execute (Join-Path $venv 'pythonw.exe') -Argument ('"{0}"' -f $server) -WorkingDirectory $project
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
        $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        Register-ScheduledTask -TaskName $startupTask -Action $run -Trigger $trigger -Principal $principal -Settings $settings -ErrorAction Stop | Out-Null
    } else {
        Enable-ScheduledTask -TaskName $startupTask -ErrorAction Stop | Out-Null
    }
    if (-not (Get-StartupTask)) { throw "Could not register $startupTask for this account." }
    Remove-LegacyTask
}

function Remove-LegacyTask {
    # Only after the new task exists, and only our own (same script argument): two sign-in tasks would start two servers.
    $old = Get-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue
    if ($old -and $old.Actions.Count -eq 1 -and $old.Actions[0].Arguments -eq ('"{0}"' -f $server)) {
        try { Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction Stop }
        catch { Write-Warning "The old task $legacyTask could not be removed ($($_.Exception.Message.Trim())); remove it in Task Scheduler." }
    }
}

function Disable-LoginStart {
    if (Get-StartupTask) { Unregister-ScheduledTask -TaskName $startupTask -Confirm:$false }
    Remove-LegacyTask
}

function Get-Tailscale {
    $command = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    $default = Join-Path $env:ProgramFiles 'Tailscale/tailscale.exe'
    if (Test-Path -LiteralPath $default) { return $default }
    return $null
}

function Test-Server {
    try { Invoke-RestMethod -TimeoutSec 2 -Uri 'http://127.0.0.1:8765/status' | Out-Null; return $true } catch { return $false }
}

function Start-CallServer {
    if (Test-Server) { return }
    Start-Process -FilePath (Join-Path $venv 'pythonw.exe') -ArgumentList ('"{0}"' -f $server) -WorkingDirectory $project -WindowStyle Hidden
    for ($i = 0; $i -lt 60; $i++) { if (Test-Server) { return }; Start-Sleep -Milliseconds 500 }
    throw 'The voice-call server did not start. Run it in a terminal to see the error: ' + (Join-Path $venv 'python.exe') + " $server"
}

switch ($Action) {
    'Install' {
        if (Get-Tailscale) { Write-Output 'Tailscale is already installed.'; break }
        winget install --id Tailscale.Tailscale --exact --source winget --accept-package-agreements
        if ($LASTEXITCODE -ne 0) { throw "Tailscale installation did not complete (winget exit code $LASTEXITCODE). Approve the Windows UAC prompt when it appears and try again." }
        Write-Output 'Next: run "tailscale up" and sign in, then install Tailscale on your phone with the same account.'
    }
    'Start' { Start-CallServer; Write-Output 'Voice-call server running on http://127.0.0.1:8765 (this PC only).' }
    'Stop' {
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
            Where-Object { $_.CommandLine -like "*voice_call_server.py*" } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
        Write-Output 'Voice-call server stopped (the tailnet listener, if enabled, stays configured).'
    }
    'Enable' {
        $tailscale = Get-Tailscale
        if (-not $tailscale) { throw "Tailscale is not installed. Run: $again Install" }
        # Before anything is published: only one Tailscale login may reach the sign-in page. Without it, everyone on the tailnet
        # and everyone this PC is shared with could.
        $python = Join-Path $venv 'python.exe'
        $answer = & $python $server --restrict-login
        if ($LASTEXITCODE -ne 0) { throw "Iris was not published: your Tailscale login could not be read. Open Tailscale and sign in, or choose the login yourself: $again AllowLogin -Login you@example.com" }
        $access = $answer | ConvertFrom-Json
        Start-CallServer
        & $tailscale serve --bg --https=443 http://127.0.0.1:8765
        if ($LASTEXITCODE -ne 0) { throw 'tailscale serve failed. Run "tailscale up" first, and enable HTTPS certificates for your tailnet in the Tailscale admin console.' }
        $self = (& $tailscale status --json | ConvertFrom-Json).Self.DNSName.TrimEnd('.')
        $pin = (& (Join-Path $venv 'python.exe') $server --show-pin | ConvertFrom-Json).pin
        Write-Output "On your phone (Tailscale connected), open:  https://$self/"
        if ($access.changed) { Write-Output "Only this Tailscale login can reach Iris now: $($access.tailscale_login)" }
        else { Write-Output "Only this Tailscale login can reach Iris (already set): $($access.tailscale_login)" }
        Write-Output "To change it: $again AllowLogin -Login you@example.com   (use -Login `"`" to let everyone on your tailnet reach the sign-in page)"
        Write-Output "Call PIN: $pin   (rotate with: $again NewPin)"
    }
    'Disable' {
        $tailscale = Get-Tailscale
        if ($tailscale) { & $tailscale serve --https=443 off }
        Disable-LoginStart
        Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
            Where-Object { $_.CommandLine -like "*voice_call_server.py*" } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
        Write-Output 'Remote voice calls are disabled.'
    }
    'EnableStartup' {
        Enable-LoginStart
        Start-CallServer
        Write-Output "The voice-call server now starts at login ($startupTask, your account, no admin) and is running."
    }
    'DisableStartup' { Disable-LoginStart; Write-Output 'The voice-call server no longer starts at login.' }
    'Status' {
        $job = Get-StartupTask
        [pscustomobject]@{
            TailscaleInstalled = [bool](Get-Tailscale)
            ServerRunning      = Test-Server
            StartsAtLogin      = if ($job) { "$($job.State)" } else { 'no' }
        }
        $tailscale = Get-Tailscale
        if ($tailscale) { & $tailscale serve status }
    }
    'Pin' { & (Join-Path $venv 'python.exe') $server --show-pin }
    'NewPin' { & (Join-Path $venv 'python.exe') $server --new-pin }
    'SetPin' { & (Join-Path $venv 'python.exe') $server --set-pin $Pin }
    'AllowLogin' { & (Join-Path $venv 'python.exe') $server "--allow-login=$Login" }
}
