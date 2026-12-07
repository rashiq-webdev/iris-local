param(
    [ValidateSet('Enable','Disable','Status','Uninstall')]
    [string]$Action = 'Status'
)
$ErrorActionPreference = 'Stop'
$task = 'Iris-LocalDashboard'
$legacyTask = 'OpenJarvis-LocalDashboard'   # the name before the 2026-12 rename
$app = (Resolve-Path (Join-Path $PSScriptRoot '../dashboard.py')).Path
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
            $launch = New-ScheduledTaskAction -Execute $pythonw -Argument $command
            $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
            $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
            $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
            Register-ScheduledTask -TaskName $task -Action $launch -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
        }
        $old = Get-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue
        if ($old -and $old.Actions.Count -eq 1 -and $old.Actions[0].Arguments -eq $command) {
            try { Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false -ErrorAction Stop } catch { }
        }
    }
    'Disable' { if ($existing) { Disable-ScheduledTask -TaskName $task | Out-Null } }
    'Uninstall' { if ($existing) { Unregister-ScheduledTask -TaskName $task -Confirm:$false } }
    'Status' {
        if ($existing) { $existing | Select-Object TaskName,State } else { 'Dashboard startup is unregistered.' }
    }
}
