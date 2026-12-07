param(
    [ValidateSet('Start','Stop','RunOnce','Status','Logs','EnableStartup','DisableStartup','Uninstall')]
    [string]$Action = 'Status'
)
# Background monitor: Claude status every 5 minutes, reminders and watches every minute, Windows notifications.
# Login start uses the Task Scheduler task when this account can manage it; otherwise (for example when a task
# with the same name was created from an elevated prompt) it uses a shortcut in your Startup folder.
# Both run as your normal user. The monitor's own lock file prevents two copies from running.
$ErrorActionPreference = 'Stop'
# The older name 'OpenJarvis-ClaudeStatusMonitor' exists on this PC as an elevated task this account cannot
# manage; it is harmless because the monitor's lock file allows only one running copy.
$task = 'Iris-BackgroundMonitor'
$legacyTask = 'OpenJarvis-BackgroundMonitor'   # the name before the 2026-12 rename
$root = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
$script = (Resolve-Path (Join-Path $PSScriptRoot '../skills/claude-status/scripts/monitor_claude.py')).Path
$argument = '"{0}"' -f $script
$shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'Iris background monitor.lnk'
$legacyShortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'Jarvis background monitor.lnk'

function Get-Pythonw {
    $python = & py -3.11 -c 'import sys; print(sys.executable)'
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 is required.' }
    return (Join-Path (Split-Path $python) 'pythonw.exe')
}

function Get-MonitorProcess {
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like '*monitor_claude.py*' -and $_.CommandLine -notlike '*--once*' }
}

function Get-OwnTask {
    $job = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    if ($job -and ($job.Actions.Count -ne 1 -or $job.Actions[0].Arguments -ne $argument)) {
        throw 'A scheduled task with this name belongs to another installation.'
    }
    return $job
}

function Register-OwnTask {
    # Returns $true when the scheduled task is registered and usable by this account.
    try {
        $job = Get-OwnTask
        if (-not $job) {
            $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
            $run = New-ScheduledTaskAction -Execute (Get-Pythonw) -Argument $argument
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
            $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName $task -Action $run -Trigger $trigger -Principal $principal -Settings $settings -ErrorAction Stop | Out-Null
        } else {
            Enable-ScheduledTask -TaskName $task -ErrorAction Stop | Out-Null
        }
        $registered = [bool](Get-OwnTask)
        if ($registered) {
            # The pre-rename task and shortcut are dropped once the new task exists (two would start two monitors).
            $old = Get-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue
            if ($old -and $old.Actions.Count -eq 1 -and $old.Actions[0].Arguments -eq $argument) {
                try { Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction Stop } catch { }
            }
            Remove-Item -LiteralPath $legacyShortcut -ErrorAction SilentlyContinue
        }
        return $registered
    } catch {
        Write-Warning "Task Scheduler entry '$task' cannot be managed by this account ($($_.Exception.Message.Trim())). Using the Startup folder instead."
        return $false
    }
}

function Set-StartupShortcut {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($shortcut)
    $link.TargetPath = Get-Pythonw
    $link.Arguments = $argument
    $link.WorkingDirectory = Split-Path $script
    $link.Description = 'Iris background monitor (Claude status, reminders, alerts)'
    $link.Save()
}

function Start-Monitor {
    if (Get-MonitorProcess) { return 'already running' }
    Start-Process -FilePath (Get-Pythonw) -ArgumentList $argument -WorkingDirectory (Split-Path $script) -WindowStyle Hidden
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Milliseconds 500
        if (Get-MonitorProcess) { return 'started' }
    }
    throw 'The monitor did not stay running. Run ".\scripts\monitor.ps1 RunOnce" to see the error.'
}

function Stop-Monitor {
    $job = $null
    try { $job = Get-OwnTask } catch { }
    if ($job) { try { Stop-ScheduledTask -TaskName $task } catch { } }
    Get-MonitorProcess | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
}

switch ($Action) {
    { $_ -in 'Start','EnableStartup' } {
        if (Register-OwnTask) {
            Remove-Item -LiteralPath $shortcut -ErrorAction SilentlyContinue
            $via = 'Task Scheduler'
        } else {
            Set-StartupShortcut
            $via = 'Startup folder shortcut'
        }
        $state = Start-Monitor
        Write-Output "Monitor $state. Starts at login via: $via."
    }
    'Stop' { Stop-Monitor; Write-Output 'Monitor stopped (it will start again at next login).' }
    { $_ -in 'DisableStartup','Uninstall' } {
        try {
            if (Get-OwnTask) {
                Disable-ScheduledTask -TaskName $task | Out-Null
                if ($_ -eq 'Uninstall') { Unregister-ScheduledTask -TaskName $task -Confirm:$false }
            }
        } catch [Microsoft.Management.Infrastructure.CimException] {
            Write-Warning "Task '$task' cannot be changed by this account; remove it from an elevated prompt with: schtasks /delete /tn $task /f"
        }
        Remove-Item -LiteralPath $shortcut, $legacyShortcut -ErrorAction SilentlyContinue
        Stop-Monitor
        Write-Output 'Monitor stopped and login start removed.'
    }
    'RunOnce' { & py -3.11 $script --once; exit $LASTEXITCODE }
    'Status' {
        $process = Get-MonitorProcess
        $taskState = try { (Get-OwnTask).State } catch { 'not manageable by this account' }
        $status = Join-Path $root 'claude-status.json'
        [pscustomobject]@{
            Running            = [bool]$process
            ProcessId          = ($process | Select-Object -First 1).ProcessId
            ScheduledTask      = if ($taskState) { $taskState } else { 'none' }
            StartupShortcut    = Test-Path -LiteralPath $shortcut
            LastClaudeCheck    = if (Test-Path -LiteralPath $status) { (Get-Item -LiteralPath $status).LastWriteTime } else { 'never' }
        }
    }
    'Logs' {
        $log = Join-Path $root 'claude-monitor.log'
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 50 } else { 'No monitor log yet.' }
    }
}
