# Install or update Iris on this PC for the current Windows user (D3). No administrator rights, nothing outside
# the install folder except a per-user sign-in task (skip it with -NoTask).
#
#   .\install.ps1                         install from this folder (a staged payload: scripts\stage_payload.py)
#   .\install.ps1 -Root <folder> -NoTask -NoStart      a test install somewhere else, without the task or the server
#   .\install.ps1 -Python <python.exe>    use an existing Python 3.11 instead of downloading one
#
# What it downloads (only what's missing), each from its official source:
#   - Python 3.11 (the "python" package of the Python core team on nuget.org: a plain zip, no installer, no registry
#     entries), checked against the SHA-256 pinned below. Not used when -Python is given.
#   - Iris's Python packages from PyPI (requirements\core.txt: exact versions, installed without resolution).
# It refuses to touch a folder that holds an Iris install it didn't make (no install.json there), so it never
# changes a hand-made setup.
param(
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'),
    [string]$Source = (Split-Path -Parent $PSScriptRoot),
    [string]$Python = '',
    [switch]$NoTask,
    [switch]$NoStart,
    # Voice: speech recognition, the English voice and the voice lock (requirements\speech.txt, about 690 MB of
    # packages, and requirements\speech-models.json, about 505 MB of models). Every model is checked against its
    # SHA-256 before it is used.
    [switch]$Speech,
    # A folder with the same layout as the models (for example another Iris data folder, or an offline copy):
    # files are copied from it instead of downloaded, and checked the same way.
    [string]$ModelSource = '',
    # Voice on an NVIDIA graphics card (requirements\gpu-speech.txt: CUDA 12 + cuDNN 9, about 2.2 GB). Needs -Speech
    # and an NVIDIA driver (nvidia-smi.exe); without it voice runs on the processor.
    [switch]$GpuSpeech,
    # The local AI model's runtime: Ollama's official Windows installer (about 1.95 GB; per user, no administrator
    # rights), run only if its code signature is valid and from Ollama Inc. Skipped when Ollama is already installed.
    # The model itself is downloaded later from Iris Desktop > Models.
    [switch]$Ollama,
    # Use Iris's own Python 3.11 (the pinned download) even when this PC already has one.
    [switch]$DownloadPython
)
$ErrorActionPreference = 'Stop'
# Windows PowerShell 5.1 draws a progress bar for Invoke-WebRequest and slows large downloads about 7x
# (measured: 37 MB vs 244 MB in 30 s on the 1.95 GB Ollama installer). Turn it off for this script.
$ProgressPreference = 'SilentlyContinue'
if ($GpuSpeech -and -not $Speech) { throw '-GpuSpeech adds to the voice step: use it together with -Speech.' }
if ($GpuSpeech -and -not (Test-Path (Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'))) {
    throw 'No NVIDIA driver on this PC (nvidia-smi.exe is missing), so the GPU voice libraries would not be used.'
}

# Python 3.11.9 from nuget.org (the Python core team's "python" package: a plain zip, no installer, no registry entries).
# Checksum recorded 2026-11-29 after checking the package: its python.exe is validly signed by the Python Software
# Foundation, and it has venv and ensurepip. The extracted python.exe is checked for that signature again on every install.
$PythonPackage = 'https://www.nuget.org/api/v2/package/python/3.11.9'
$PythonSha256 = '9283876D58C017E0E846F95B490DA3BCA0FC0A6EE1134B2870677CFB7EEC3C67'

$TaskName = 'Iris-Server'
$OldTaskName = 'Jarvis-Server'   # the name before the 2026-12 rename: removed once the new task is registered
$marker = Join-Path $Root 'install.json'
$started = Join-Path $Root 'install.started'   # a run of ours began here (a failed one is resumed, not refused)
$venv = Join-Path $Root 'venv'
$server = Join-Path $Root 'server'

function Step($text) { Write-Output "== $text" }
function Invoke-Native([string]$exe, [string[]]$arguments) {
    # Windows PowerShell 5.1 turns a native tool's stderr into errors under 'Stop': judge by the exit code.
    $ErrorActionPreference = 'Continue'
    & $exe @arguments 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "$(Split-Path -Leaf $exe) failed (exit $code)" }
}

# <move-code>
if (-not $renameTries) { $renameTries = 8 }
function Move-Code([string]$from, [string]$to) {
    # Rename the folder. A program Iris started (Ollama, adb) can have it as its working folder: Windows then refuses the rename but
    # not moving what is inside. The main file leaves first and arrives last, so a folder without it is an unfinished move.
    for ($try = 1; $try -le $renameTries -and -not (Test-Path -LiteralPath $to); $try++) {
        try { Move-Item -LiteralPath $from -Destination $to -ErrorAction Stop; return }
        catch { if ($try -lt $renameTries) { Start-Sleep -Seconds 2 } }  # a file still held open for a moment
    }
    New-Item -ItemType Directory -Force -Path $to | Out-Null
    $leaving = $from -eq $server
    $items = Get-ChildItem -LiteralPath $from -Force | Sort-Object { ($_.Name -eq 'voice_call_server.py') -ne $leaving }
    foreach ($item in $items) {
        $target = Join-Path $to $item.Name
        if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction Stop }
        Move-Item -LiteralPath $item.FullName -Destination $target -ErrorAction Stop
    }
    Remove-Item -LiteralPath $from -Force -ErrorAction SilentlyContinue
}
# </move-code>

# 1. Never touch someone else's install
if ((Test-Path -LiteralPath $venv) -and -not (Test-Path -LiteralPath $marker) -and -not (Test-Path -LiteralPath $started)) {
    throw "$Root already holds an Iris setup that this installer didn't make. Nothing was changed."
}
# A caller may hand over a verbatim path (\\?\C:\...), which Windows PowerShell 5.1's Join-Path rejects.
if ($Source -like '\\[?]\UNC\*') { $Source = '\\' + $Source.Substring(8) } elseif ($Source -like '\\[?]\*') { $Source = $Source.Substring(4) }
$payload = Join-Path $Source 'voice_call_server.py'
if (-not (Test-Path -LiteralPath $payload)) { throw "$Source isn't an Iris payload (no voice_call_server.py)." }
if (Test-Path -LiteralPath (Join-Path $Source 'unlock_agent.py')) { throw "$Source isn't a release payload (stage it first)." }
if (-not $NoStart -and -not (Test-Path -LiteralPath $marker)) {
    # A first install must start its own server; another Iris answering on the port would make that look done.
    $answering = $false
    try { $answering = [bool](Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/health' -TimeoutSec 2).ok } catch { }
    if ($answering) { throw 'Another Iris is already running on this PC (127.0.0.1:8765). Stop it first, or use -NoStart.' }
}
New-Item -ItemType Directory -Force -Path $Root | Out-Null
if (-not (Test-Path -LiteralPath $marker)) { Set-Content -LiteralPath $started -Value (Get-Date -Format s) -Encoding utf8 }

# An update that was interrupted mid-swap left the previous code in server.old: put it back first.
# <repair>
if ((Test-Path -LiteralPath "$server.old\voice_call_server.py") -and -not (Test-Path -LiteralPath "$server\voice_call_server.py")) {
    Move-Code "$server.old" $server
}
# </repair>

# 2. Python: the one given, else a Python 3.11 already on this PC (the py launcher), else the pinned download
if (-not $Python -and -not $DownloadPython) {
    $ErrorActionPreference = 'Continue'
    $found = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found.Trim())) {
        $Python = $found.Trim()
        Step "Using Python 3.11 already on this PC"
    }
}
if (-not $Python) {
    $Python = Join-Path $Root 'python311\python.exe'
    if (-not (Test-Path -LiteralPath $Python)) {
        Step 'Downloading Python 3.11 (nuget.org)'
        $download = Join-Path $env:TEMP "jarvis-python-$PID.nupkg"
        Invoke-WebRequest $PythonPackage -OutFile $download -UseBasicParsing
        $hash = (Get-FileHash $download -Algorithm SHA256).Hash
        if ($hash -ne $PythonSha256) { Remove-Item -LiteralPath $download; throw "The Python download doesn't match its checksum ($hash)." }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $unpacked = Join-Path $env:TEMP "jarvis-python-$PID"
        [IO.Compression.ZipFile]::ExtractToDirectory($download, $unpacked)
        $check = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Source 'scripts\check-signature.ps1') `
            -Path (Join-Path $unpacked 'tools\python.exe') -Publisher 'Python Software Foundation'
        if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $unpacked, $download -Recurse -Force; throw "Python was not installed: $check" }
        Move-Item -LiteralPath (Join-Path $unpacked 'tools') -Destination (Join-Path $Root 'python311')
        Remove-Item -LiteralPath $unpacked, $download -Recurse -Force
    } else {
        $check = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Source 'scripts\check-signature.ps1') `
            -Path $Python -Publisher 'Python Software Foundation'
        if ($LASTEXITCODE -ne 0) { throw "Iris's Python in $Root failed its signature check: $check" }
    }
}
$version = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($version -ne '3.11') { throw "Iris needs Python 3.11 ($Python is $version)." }

# 3. The environment and Iris's packages
if (-not (Test-Path -LiteralPath (Join-Path $venv 'Scripts\python.exe'))) {
    Step 'Creating the Python environment'
    Invoke-Native $Python @('-m', 'venv', $venv)
}
$venvPython = Join-Path $venv 'Scripts\python.exe'
Step 'Installing Iris''s packages (PyPI, exact versions)'
Invoke-Native $venvPython @('-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-deps',
    '--index-url', 'https://pypi.org/simple', '-r', (Join-Path $Source 'requirements\core.txt'))

# 3b. Voice (optional): its packages, then its models, each checked against the pinned SHA-256
if ($Speech) {
    Step 'Installing the voice packages (PyPI, exact versions)'
    Invoke-Native $venvPython @('-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-deps',
        '--index-url', 'https://pypi.org/simple', '-r', (Join-Path $Source 'requirements\speech.txt'))
    if ($GpuSpeech) {
        Step 'Installing the NVIDIA voice libraries (PyPI, exact versions, about 2.2 GB)'
        Invoke-Native $venvPython @('-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-deps',
            '--index-url', 'https://pypi.org/simple', '-r', (Join-Path $Source 'requirements\gpu-speech.txt'))
    }
    $manifest = Get-Content -Raw (Join-Path $Source 'requirements\speech-models.json') | ConvertFrom-Json
    foreach ($model in $manifest.models) {
        $target = Join-Path $Root ($model.path -replace '/', '\')
        if ((Test-Path -LiteralPath $target) -and (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $model.sha256) { continue }
        New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
        $partial = "$target.partial"
        if ($ModelSource) {
            Step "Copying $($model.path)"
            Copy-Item -LiteralPath (Join-Path $ModelSource ($model.path -replace '/', '\')) -Destination $partial -Force
        } else {
            Step "Downloading $($model.path) ($([math]::Round($model.size / 1MB)) MB; $($model.licence))"
            Invoke-WebRequest $model.url -OutFile $partial -UseBasicParsing
        }
        $hash = (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash
        if ($hash -ne $model.sha256) {
            Remove-Item -LiteralPath $partial -Force
            throw "$($model.path) doesn't match its checksum (got $hash). Nothing was replaced."
        }
        Move-Item -LiteralPath $partial -Destination $target -Force
    }
}

# 3c. Ollama (optional): the official installer, checked by its code signature (it changes with every release)
if ($Ollama) {
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        Step 'Ollama is already installed'
    } else {
        Step 'Downloading Ollama''s installer (ollama.com, about 1.95 GB)'
        $setup = Join-Path $env:TEMP "OllamaSetup-$PID.exe"
        Invoke-WebRequest 'https://ollama.com/download/OllamaSetup.exe' -OutFile $setup -UseBasicParsing
        $check = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Source 'scripts\check-signature.ps1') `
            -Path $setup -Publisher 'Ollama Inc.'
        if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $setup -Force; throw "Ollama's installer was not run: $check" }
        Step "Installing Ollama ($check)"
        # Not -Wait: Ollama's installer starts the Ollama tray app and server when it finishes, and -Wait also waits for those
        # children, which never exit (the set-up step hung for 25+ minutes on a clean VM). Wait for the installer process only.
        $process = Start-Process $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-' -PassThru
        if (-not $process.WaitForExit(900000)) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue; throw "Ollama's installer did not finish within 15 minutes." }
        Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
        if ($process.ExitCode -ne 0) { throw "Ollama's installer stopped (exit $($process.ExitCode))." }
    }
}

# 4. The code: copy next to the old one, stop the server, swap, so a failed copy leaves the old version working
Step 'Copying Iris'
$next = "$server.new"
$old = "$server.old"
if (Test-Path -LiteralPath $next) { Remove-Item -LiteralPath $next -Recurse -Force }
Copy-Item -LiteralPath $Source -Destination $next -Recurse
# Stop every Iris server process that runs from the server folder (the server and its helpers), then WAIT until they have exited:
# Stop-Process returns before Windows releases the files, and moving the folder straight away failed with "in use" (found by the
# Beta 2 update test on a clean VM, which also left the stopped server down).
$serverKey = $server.ToLowerInvariant()
$stopped = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($serverKey) })
$stopped | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
if ($stopped.Count) { Wait-Process -Id ($stopped | ForEach-Object { $_.ProcessId }) -Timeout 30 -ErrorAction SilentlyContinue }
function Restart-OldServer { if ($stopped.Count -and -not $NoTask -and -not $NoStart) { Start-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue } }
# <swap>
if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
try {
    if (Test-Path -LiteralPath $server) { Move-Code $server $old }
    Move-Code $next $server
} catch {
    $why = $_.Exception.Message
    if (Test-Path -LiteralPath "$old\voice_call_server.py") { Move-Code $old $server }
    Restart-OldServer  # never leave the PC with the server stopped because an update failed
    throw "The new version couldn't be put in place, so the previous one was kept: $why"
}
if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
# </swap>

# 5. Start at sign-in (this user only)
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$main = Join-Path $server 'voice_call_server.py'
if (-not $NoTask) {
    Step "Starting Iris at sign-in (task $TaskName, this user only)"
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$main`"" -WorkingDirectory $server
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
        -Settings $settings -Force | Out-Null
    # Two sign-in tasks would start two servers: drop the pre-rename one now that the new one exists.
    if (Get-ScheduledTask -TaskName $OldTaskName -ErrorAction SilentlyContinue) {
        try { Unregister-ScheduledTask -TaskName $OldTaskName -Confirm:$false -ErrorAction Stop }
        catch { Write-Warning "The old task $OldTaskName could not be removed ($($_.Exception.Message.Trim())); remove it in Task Scheduler." }
    }
}

# 6. The marker that makes this folder ours (and lets the next run update it)
$info = @{ version = (Get-Date -Format 'yyyy.MM.dd.HHmm'); python = $Python; task = (-not $NoTask) }
$info | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding utf8
Remove-Item -LiteralPath $started -Force -ErrorAction SilentlyContinue

# 7. Start and check
if (-not $NoStart) {
    Step 'Starting Iris'
    if ($NoTask) { Start-Process $pythonw -ArgumentList "`"$main`"" -WorkingDirectory $server }
    else { Start-ScheduledTask -TaskName $TaskName }
    $ready = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        try { if ((Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/health' -TimeoutSec 2).ok) { $ready = $true; break } } catch { }
    }
    if (-not $ready) { throw 'Iris was installed but did not answer on 127.0.0.1:8765. See voice-call.log in the install folder.' }
}
Write-Output "Iris is installed in $Root."
