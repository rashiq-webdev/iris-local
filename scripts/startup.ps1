param(
    [ValidateSet('Enable','Disable','Status','Uninstall')]
    [string]$Action = 'Status'
)
$ErrorActionPreference = 'Stop'
$task = 'Iris-Server'   # the windowless server (voice_call_server.py): the old HUD window (dashboard.py) is not started
$legacyTask = 'Iris-LocalDashboard'   # the earlier dashboard task; OpenJarvis-LocalDashboard is the pre-2026-12 name
$app = (Resolve-Path (Join-Path $PSScriptRoot '../voice_call_server.py')).Path
$command = '"{0}"' -f $app
$pythonw = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/pythonw.exe'
$existing = Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
if ($existing -and ($existing.Actions.Count -ne 1 -or
    $existing.Actions[0].Execute -ne $pythonw -or $existing.Actions[0].Arguments -ne $command)) {
    throw 'A task with this name belongs to another installation.'
}
switch ($Action) {
    'Enable' {
        if (-not (Test-Path -LiteralPath $pythonw)) { throw 'The project Python environment is missing.' }
        if ($existing) {
            Enable-ScheduledTask -TaskName $task | Out-Null
        } else {
            $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
            $launch = New-ScheduledTaskAction -Execute $pythonw -Argument $command -WorkingDirectory (Split-Path $app)
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
            $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName $task -Action $launch -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        }
        foreach ($name in $legacyTask, 'OpenJarvis-LocalDashboard') {
            $old = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
            if ($old -and $old.Actions.Count -eq 1 -and $old.Actions[0].Arguments -match 'dashboard\.py') {
                try { Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction Stop } catch { }
            }
        }
    }
    'Disable' { if ($existing) { Disable-ScheduledTask -TaskName $task | Out-Null } }
    'Uninstall' { if ($existing) { Unregister-ScheduledTask -TaskName $task -Confirm:$false } }
    'Status' {
        if ($existing) { $existing | Select-Object TaskName,State } else { 'Dashboard startup is unregistered.' }
    }
}
