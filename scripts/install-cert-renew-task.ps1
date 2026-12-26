<#
 Registers (or removes) the per-user weekly task "Iris-CertRenew" that renews the private-VPN listener's certificate.
   .\scripts\install-cert-renew-task.ps1             install (or replace) the task
   .\scripts\install-cert-renew-task.ps1 -Uninstall  remove it
   .\scripts\install-cert-renew-task.ps1 -Status     show whether it is installed
 No administrator rights: the task is yours, runs only while you are logged in, has no console window (pythonw), and
 catches up at the next logon if the PC was off at the scheduled time. It only runs `renew`, which does nothing until
 30 days or fewer are left. Store the DuckDNS token first: .\scripts\iris-cert.ps1 store-token
#>
param([switch]$Uninstall, [switch]$Status)
$ErrorActionPreference = 'Stop'
$name = 'Iris-CertRenew'
$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue

if ($Status) {
    if ($existing) { $info = Get-ScheduledTaskInfo -TaskName $name; "$name is installed. Last run: $($info.LastRunTime) (result $($info.LastTaskResult)). Next run: $($info.NextRunTime)." }
    else { "$name is not installed." }
    return
}
if ($Uninstall) {
    if ($existing) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; "$name removed." } else { "$name was not installed." }
    return
}

$pythonw = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw 'Iris is not installed for this Windows user. Install it first.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m jarvis_core.cert_renew renew' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At '10:00'
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'Renews the Iris private-VPN listener certificate (does nothing until 30 days or fewer are left).' -Force | Out-Null
"$name installed: weekly on Monday at 10:00 as $user, only while you are logged in, no window, no administrator rights."
