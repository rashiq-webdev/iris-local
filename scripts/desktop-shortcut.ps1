# Creates (or removes with -Remove) the "Jarvis" launcher on your desktop and in the Start menu.
# It opens the holographic HUD with no console window; if Jarvis is already running, it brings that window forward.
#
# -Shared: also put a "Jarvis (shared)" launcher on the desktop and Start menu of EVERY Windows account on this PC.
# It starts Jarvis's helper in that account (session_agent.py from %ProgramData%\JarvisShared, so Jarvis can see and
# control that account's screen while it is in front; it also adds itself to that account's sign-in startup) and
# opens the running Jarvis in an Edge app window (http://127.0.0.1:8765, this PC only; sign in with the call PIN).
# Jarvis itself keeps running in this account. Writing to the shared desktop needs one administrator approval (UAC).
param([switch]$Remove, [switch]$Shared)
$root = Split-Path -Parent $PSScriptRoot

if ($Shared) {
    $publicDir = Join-Path ([Environment]::GetFolderPath('CommonDocuments')) 'Jarvis'
    $targets = @(
        (Join-Path ([Environment]::GetFolderPath('CommonDesktopDirectory')) 'Jarvis (shared).lnk'),
        (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'Jarvis (shared).lnk')
    )
    if ($Remove) {
        $command = ($targets | ForEach-Object { "Remove-Item -LiteralPath '$_' -ErrorAction SilentlyContinue" }) -join '; '
        Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', $command
        Remove-Item -LiteralPath $publicDir -Recurse -ErrorAction SilentlyContinue
        'Removed the shared launcher.'
        return
    }
    $edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
              "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
    if (-not $edge) { throw 'Microsoft Edge was not found.' }
    # Other accounts can't read this account's folders, so the icon goes to Public Documents.
    New-Item -ItemType Directory -Force $publicDir | Out-Null
    Copy-Item -LiteralPath (Join-Path $root 'static\icons\jarvis.ico') -Destination (Join-Path $publicDir 'jarvis.ico') -Force
    $staged = Join-Path $publicDir 'Jarvis (shared).lnk'
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($staged)
    # The helper opens the HUD itself (--open-hud) and adds itself to the account's sign-in startup (--install).
    $link.TargetPath = 'C:\ProgramData\JarvisShared\python\pythonw.exe'
    $link.Arguments = '"C:\ProgramData\JarvisShared\app\session_agent.py" --install --open-hud'
    $link.WorkingDirectory = 'C:\ProgramData\JarvisShared\app'
    $link.IconLocation = (Join-Path $publicDir 'jarvis.ico') + ',0'
    $link.Description = 'Open Jarvis and let it see and control this account''s screen. Sign in with the call PIN.'
    $link.Save()
    $command = ($targets | ForEach-Object { "Copy-Item -LiteralPath '$staged' -Destination '$_' -Force" }) -join '; '
    Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $command
    foreach ($path in $targets) { if (Test-Path -LiteralPath $path) { "Created $path" } else { "NOT created (approval declined?): $path" } }
    return
}

$pythonw = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal/venv/Scripts/pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw 'OpenJarvis project environment is missing. Run .\scripts\setup.ps1 first.' }
$places = @(
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Jarvis.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Programs')) 'Jarvis.lnk')
)
foreach ($path in $places) {
    if ($Remove) { if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Confirm:$false; "Removed $path" }; continue }
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $pythonw
    $link.Arguments = '"' + (Join-Path $root 'dashboard.py') + '"'
    $link.WorkingDirectory = $root
    $link.IconLocation = (Join-Path $root 'static\icons\jarvis.ico') + ',0'
    $link.Description = 'Open the Jarvis HUD'
    $link.Save()
    "Created $path"
}
