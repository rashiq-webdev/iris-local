param([switch]$Apply, [switch]$RemoveData, [switch]$NoBackup)
# Clean uninstall of Iris (Iris 2.0 milestone 8.6).
#
#   .\scripts\uninstall.ps1                      # shows what would be removed; changes nothing
#   .\scripts\uninstall.ps1 -Apply               # removes Iris's tasks, shortcuts, Claude Code hooks and API keys
#   .\scripts\uninstall.ps1 -Apply -RemoveData   # ...and the data folder (a backup goes to Documents\Iris backups
#                                                #    first, unless -NoBackup)
#
# Left alone: this code folder (delete it yourself), Ollama and its models, the phone app (uninstall it on the
# phone), and anything in C:\ProgramData (JarvisShared, JarvisUnlock) unless this runs as administrator.
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot
$data = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
$python = Join-Path $data 'venv\Scripts\python.exe'
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$verb = if ($Apply) { 'Removing' } else { 'Would remove' }

function Step($text) { Write-Output "$verb $text" }

# 1. Running Iris processes (the server, dashboards, monitors) from this install's Python.
$running = Get-CimInstance Win32_Process | Where-Object {
    ($_.Name -in 'python.exe', 'pythonw.exe') -and $_.CommandLine -and (
        $_.CommandLine -like "*$data*" -or $_.CommandLine -like "*$project*") }
foreach ($process in $running) {
    Step "process $($process.ProcessId) ($($process.Name))"
    if ($Apply) { Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue }
}

# 2. Scheduled tasks: the pre-rename names (OpenJarvis-*, Jarvis-Server) and the current Iris-* ones.
foreach ($task in Get-ScheduledTask -TaskName 'OpenJarvis-*', 'Jarvis-Server', 'Iris-Server', 'Iris-VoiceCallServer*', 'Iris-BackgroundMonitor', 'Iris-LocalDashboard', 'Iris-CertRenew', 'Iris-Unlocker', 'Iris-SecureProbe' -ErrorAction SilentlyContinue) {
    Step "scheduled task $($task.TaskName)"
    if ($Apply) {
        try { Unregister-ScheduledTask -TaskName $task.TaskName -Confirm:$false }
        catch { Write-Warning "  $($task.TaskName) needs administrator rights: $($_.Exception.Message.Trim())" }
    }
}

# 3. Shortcuts.
$links = @(
    (Join-Path ([Environment]::GetFolderPath('Startup')) 'Iris background monitor.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Startup')) 'Jarvis background monitor.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Jarvis.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Iris.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Iris.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Iris HUD.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Iris HUD.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Jarvis HUD.lnk'))
if ($admin) {
    $links += (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Iris (shared).lnk'),
              (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Iris (shared).lnk'),
              (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Jarvis (shared).lnk'),
              (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Jarvis (shared).lnk')
}
foreach ($link in $links | Where-Object { Test-Path -LiteralPath $_ }) {
    Step "shortcut $link"
    if ($Apply) { Remove-Item -LiteralPath $link -Force }
}

# 4. Claude Code hooks and 5. API keys (Python edits Claude Code's settings.json safely and keeps a copy).
if (Test-Path -LiteralPath $python) {
    $flag = if ($Apply) { 'True' } else { 'False' }
    $code = "import sys; sys.path.insert(0, r'$project'); from jarvis_core import maintenance as m; " +
            "print(m.remove_claude_hooks(apply=$flag)); print(','.join(m.remove_credentials(apply=$flag)))"
    $out = & $python -I -c $code
    if ($LASTEXITCODE -ne 0) { throw 'Could not check the Claude Code hooks and API keys.' }
    Step "$($out[0]) Iris hook entries from Claude Code's settings (a copy is kept as settings.json.before-jarvis-uninstall)"
    if ($out[1]) { Step "API keys from Windows Credential Manager: $($out[1])" }
} else {
    Write-Warning 'Iris''s Python environment is missing: remove the Claude Code hooks and iris/* and local-jarvis/* keys by hand.'
}

# 6. The data folder.
if ($RemoveData -and (Test-Path -LiteralPath $data)) {
    if ($Apply -and -not $NoBackup -and (Test-Path -LiteralPath $python)) {
        $target = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Iris backups'
        New-Item -ItemType Directory -Force $target | Out-Null
        $zip = Join-Path $target ("jarvis-backup-before-uninstall-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.zip')
        & $python -I -c "import sys; sys.path.insert(0, r'$project'); from jarvis_core import maintenance as m; m.backup(r'$zip', label='before-uninstall')"
        if ($LASTEXITCODE -ne 0) { throw 'The backup failed, so the data folder was kept.' }
        Write-Output "Backed up your data to $zip"
    }
    Step "the data folder $data (models, settings, history, notes, the Python environment)"
    if ($Apply) {
        Start-Sleep -Seconds 2  # let stopped processes release their files
        Remove-Item -LiteralPath $data -Recurse -Force
    }
} elseif (Test-Path -LiteralPath $data) {
    Write-Output "Keeping the data folder $data (add -RemoveData to delete it)"
}

# 7. C:\ProgramData (the shared-account helper and the unlocker), administrator only.
foreach ($folder in (Join-Path $env:ProgramData 'JarvisShared'), (Join-Path $env:ProgramData 'JarvisUnlock')) {
    if (-not (Test-Path -LiteralPath $folder)) { continue }
    if ($admin) {
        Step "$folder"
        if ($Apply) { Remove-Item -LiteralPath $folder -Recurse -Force }
    } else {
        Write-Output "Needs administrator: $folder (run this script as administrator to remove it)"
    }
}

Write-Output ''
if ($Apply) {
    Write-Output "Done. Still here on purpose: this code folder ($project), Ollama, and the phone app."
} else {
    Write-Output 'Nothing was changed. Run again with -Apply to do this.'
}
