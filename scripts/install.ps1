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
#   - uv from PyPI (first set-up only; pinned SHA-256): installs those packages many at a time. Deleted when set-up ends. If it
#     fails, pip installs them.
# The big downloads run side by side. Lines starting with "@@ " are the progress for the app (desktop\src\setup.ts).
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
# The app shows this line as the reason (desktop/src-tauri/src/setup.rs): the one that stopped set-up, not an earlier harmless one.
trap {
    [Console]::Error.WriteLine("SETUP FAILED: $($_.Exception.Message.Trim())")
    if (Get-Command Stop-Downloads -ErrorAction SilentlyContinue) { Stop-Downloads }
    exit 1
}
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

# uv 0.13.13 (Astral's package installer, MIT or Apache-2.0): checksum from pypi.org, recorded 2026-12-24.
$UvPackage = 'https://files.pythonhosted.org/packages/59/e9/646732e4df8bf1bae092fc6ec6ba7342e761765e21be7abc9407d55d7212/uv-0.13.13-py3-none-win_amd64.whl'
$UvSha256 = '1EA07F3B99C765389A9373B132D221DA89FE592571A10C561A7F0571C5A2292F'

$TaskName = 'Iris-Server'
$OldTaskName = 'Jarvis-Server'   # the name before the 2026-12 rename: removed once the new task is registered
$marker = Join-Path $Root 'install.json'
$started = Join-Path $Root 'install.started'   # a run of ours began here (a failed one is resumed, not refused)
$venv = Join-Path $Root 'venv'
$server = Join-Path $Root 'server'
$cache = Join-Path $Root 'setup-cache'   # downloads in progress; kept when set-up stops, so the next try carries on; deleted at the end

function Step($text) { Write-Output "== $text" }
function Invoke-Native([string]$exe, [string[]]$arguments) {
    # Windows PowerShell 5.1 turns a native tool's stderr into errors under 'Stop': judge by the exit code.
    $ErrorActionPreference = 'Continue'
    & $exe @arguments 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "$(Split-Path -Leaf $exe) failed (exit $code)" }
}

# <progress>
# What this run has to do: one item per piece of work, weighted by its size in MB (or a time worth about that many MB).
# The app shows the parts: python, iris, voice, ai, start.
$items = New-Object System.Collections.ArrayList
$script:shown = 0
$script:lastLine = ''
function Add-Work([string]$part, [double]$weight) {
    $item = @{ part = $part; weight = $weight; done = 0.0 }
    [void]$items.Add($item)
    return $item
}
function Get-Percent($some) {
    $all = 0.0; $have = 0.0
    foreach ($item in $some) { $all += $item.weight; $have += $item.weight * [Math]::Min(1.0, [Math]::Max(0.0, $item.done)) }
    if ($all -eq 0) { return 100 }
    return [int][Math]::Floor(100 * $have / $all)
}
function Show-Progress([switch]$Finished) {
    # Never goes back, and 100 only when Iris has answered.
    $percent = if ($Finished) { 100 } else { [Math]::Min(99, [Math]::Max($script:shown, (Get-Percent $items))) }
    $script:shown = $percent
    $parts = foreach ($name in 'python', 'iris', 'voice', 'ai', 'start') {
        $some = @($items | Where-Object { $_.part -eq $name })
        if ($some.Count) { "$name=$(if ($Finished) { 100 } else { Get-Percent $some })" }
    }
    $line = "@@ $percent $($parts -join ' ')"
    if ($line -ne $script:lastLine) { [Console]::Out.WriteLine($line); $script:lastLine = $line }
}
function Complete-Work($item) { $item.done = 1.0; Show-Progress }
# </progress>

# <downloads>
# Downloads that run side by side, each into "<file>.partial" and renamed when complete. A dropped connection, or set-up run
# again, carries on from what has arrived ("<file>.partial.tag" holds the server's ETag, so a file that changed starts over).
$downloads = New-Object System.Collections.ArrayList
$stallSeconds = 90
if (-not $retrySeconds) { $retrySeconds = 2, 4, 8, 16 }  # the waits between tries; the count starts again when something arrived
[Net.ServicePointManager]::DefaultConnectionLimit = 16
function Get-Size([string]$file) {
    $info = New-Object IO.FileInfo $file
    if ($info.Exists) { return $info.Length } else { return [long]0 }
}
function Open-Download($download) {
    $partial = "$($download.file).partial"
    $download.have = [long]0; $download.stage = 'answer'; $download.moved = Get-Date
    $request = [Net.WebRequest]::Create($download.url)
    $request.UserAgent = 'Iris-Setup'
    $tag = if (Test-Path -LiteralPath "$partial.tag") { "$(Get-Content -LiteralPath "$partial.tag" -TotalCount 1)" } else { '' }
    if ($tag -and (Get-Size $partial) -gt 0) {
        $download.have = Get-Size $partial
        $request.AddRange($download.have)
        $request.Headers.Add('If-Range', $tag)
    }
    $download.request = $request
    $download.start = $download.have
    $download.task = $request.GetResponseAsync()
}
function Close-Download($download) {
    if ($download.request) { try { $download.request.Abort() } catch { } }
    if ($download.stage -eq 'body') {
        try { [void]$download.task.Wait(5000) } catch { }  # it ends with an error once aborted; then the file can be closed
        $download.out.Dispose(); $download.response.Dispose()
    }
    $download.stage = ''
}
function Start-Download($item, [string]$url, [string]$file, [double]$size) {
    $download = @{ item = $item; url = $url; file = $file; size = $size; tries = 0; ended = $false; problem = '' }
    [void]$downloads.Add($download)
    if (Test-Path -LiteralPath $file) { $download.ended = $true; $item.done = 1.0 }  # complete from an earlier try
    else { New-Item -ItemType Directory -Force -Path (Split-Path $file) | Out-Null; Open-Download $download }
    return $download
}
function Update-Download($download) {
    $partial = "$($download.file).partial"
    if ($download.stage -eq 'wait') { if ((Get-Date) -ge $download.again) { Open-Download $download }; return }
    if (-not $download.task.IsCompleted) {
        $bytes = Get-Size $partial
        if ($download.stage -eq 'body') { $download.item.done = [Math]::Min(0.99, $bytes / $download.size) }
        if ($bytes -ne $download.have) { $download.have = $bytes; $download.moved = Get-Date }
        elseif (((Get-Date) - $download.moved).TotalSeconds -gt $stallSeconds) { $download.request.Abort(); $download.moved = Get-Date }
        return
    }
    $good = $download.task.Status -eq 'RanToCompletion'
    if ($good -and $download.stage -eq 'answer') {
        $download.response = $download.task.Result
        $carryOn = [int]$download.response.StatusCode -eq 206
        if (-not $carryOn) { $download.have = $download.start = [long]0 }
        $length = $download.response.ContentLength
        $download.total = if ($length -ge 0) { $download.have + $length } else { -1 }
        if ($download.total -gt 0) { $download.size = $download.total }
        $tag = "$($download.response.Headers['ETag'])"
        if ($tag -and -not $tag.StartsWith('W/')) { Set-Content -LiteralPath "$partial.tag" -Value $tag -Encoding ascii }
        else { Remove-Item -LiteralPath "$partial.tag" -Force -ErrorAction SilentlyContinue }
        $mode = if ($carryOn) { [IO.FileMode]::Append } else { [IO.FileMode]::Create }
        $download.out = New-Object IO.FileStream $partial, $mode, ([IO.FileAccess]::Write), ([IO.FileShare]::ReadWrite)
        $download.stage = 'body'; $download.moved = Get-Date
        $download.task = $download.response.GetResponseStream().CopyToAsync($download.out, 1MB)
        return
    }
    $why = if ($download.task.Exception) { $download.task.Exception.GetBaseException().Message } else { 'it stopped moving' }
    $status = 0
    try { $status = [int]$download.task.Exception.GetBaseException().Response.StatusCode } catch { }
    Close-Download $download
    $bytes = Get-Size $partial
    if ($good -and $download.total -ge 0 -and $bytes -ne $download.total) { $good = $false; $why = 'the connection was cut' }
    if ($good) {
        for ($i = 0; ; $i++) {
            try { Move-Item -LiteralPath $partial -Destination $download.file -Force; break }
            catch { if ($i -ge 40) { throw }; Start-Sleep -Milliseconds 250 }  # a virus scanner reads new files first
        }
        Remove-Item -LiteralPath "$partial.tag" -Force -ErrorAction SilentlyContinue
        $download.ended = $true; $download.item.done = 1.0
        return
    }
    if ($status -eq 416) { Remove-Item -LiteralPath $partial, "$partial.tag" -Force -ErrorAction SilentlyContinue }  # not a part of this file
    if ($bytes -gt $download.start) { $download.tries = 0 }
    if ($download.tries -lt $retrySeconds.Count) {
        $download.again = (Get-Date).AddSeconds($retrySeconds[$download.tries]); $download.tries++; $download.stage = 'wait'
    } else { $download.problem = $why; $download.ended = $true }
}
function Update-Downloads {
    foreach ($download in $downloads) { if (-not $download.ended) { Update-Download $download } }
    Show-Progress
}
function Wait-Download($download, [string]$what) {
    while (-not $download.ended) { Update-Downloads; Start-Sleep -Milliseconds 400 }
    if ($download.problem) {
        throw "$what couldn't be downloaded. Check your internet connection, then try again: it carries on from what is already here. ($($download.problem))"
    }
}
function Stop-Downloads { foreach ($download in $downloads) { if (-not $download.ended) { Close-Download $download } } }
# </downloads>

# <packages>
function Get-FolderMB([string]$folder) {
    $sum = 0.0
    try { foreach ($file in (New-Object IO.DirectoryInfo $folder).EnumerateFiles('*', 'AllDirectories')) { $sum += $file.Length } } catch { }  # files come and go
    return $sum / 1MB
}
function Invoke-Uv([string[]]$lists, $item, [double]$before, [double]$size, [string[]]$extra) {
    # True when uv installed everything. Its progress is what has arrived in its cache.
    if (-not $uv) { return $false }
    $out = Join-Path $cache 'uv.out'; $log = Join-Path $cache 'uv.log'
    $arguments = @('pip', 'install', '--no-config', '--no-deps', '--compile-bytecode', '--index-url', 'https://pypi.org/simple',
        '--cache-dir', "`"$cache\uv`"", '--python', "`"$venvPython`"") + $extra
    foreach ($list in $lists) { $arguments += @('-r', "`"$list`"") }
    $process = Start-Process $uv -ArgumentList $arguments -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $log
    $null = $process.Handle  # without this, PowerShell 5.1 loses the exit code
    while (-not $process.WaitForExit(1000)) {
        $item.done = [Math]::Max($item.done, [Math]::Min(0.97, ((Get-FolderMB "$cache\uv") - $before) / $size))
        Update-Downloads
    }
    Get-Content -LiteralPath $log -ErrorAction SilentlyContinue | ForEach-Object { [Console]::Out.WriteLine($_) }
    return ($process.ExitCode -eq 0)
}
function Install-Packages([string]$what, [string[]]$lists, $item, [double]$before, [double]$size, [string[]]$extra) {
    if (-not (Invoke-Uv $lists $item $before $size $extra)) {
        if ($uv) { Step 'The fast installer stopped; carrying on with pip (slower)' }
        & $venvPython -c 'import pip' 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) { Invoke-Native $venvPython @('-m', 'ensurepip') }
        $arguments = @('-m', 'pip', '--isolated', '--disable-pip-version-check', 'install', '--no-deps', '--index-url', 'https://pypi.org/simple')
        foreach ($list in $lists) { $arguments += @('-r', $list) }
        try { Invoke-Native $venvPython $arguments }
        catch { throw "$what couldn't be installed. Check your internet connection, then try again. ($($_.Exception.Message))" }
    }
    Complete-Work $item
}
# </packages>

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

# <start>
if (-not $port) { $port = 8765; $startSeconds = 240; $goneSeconds = 20 }
function Get-IrisProcess { Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" | Where-Object { $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($server.ToLowerInvariant()) } }
function Wait-Iris($item) {
    # The first start on a slow PC takes minutes (a virus scanner reads every new file), so wait as long as it is running.
    # $startedAt is set just before the start: a server that stops at once has written its reason before this line runs.
    $began = Get-Date; $seen = Get-Date
    while (((Get-Date) - $began).TotalSeconds -lt $startSeconds) {
        try { if ((Invoke-RestMethod "http://127.0.0.1:$port/api/v1/health" -TimeoutSec 2).ok) { return } } catch { }
        if (Get-IrisProcess) { $seen = Get-Date } elseif (((Get-Date) - $seen).TotalSeconds -gt $goneSeconds) { break }
        $item.done = [Math]::Min(0.95, 0.3 + ((Get-Date) - $began).TotalSeconds / 100); Show-Progress
        Start-Sleep -Milliseconds 700
    }
    $running = Get-IrisProcess
    $taken = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Where-Object { @($running | ForEach-Object { $_.ProcessId }) -notcontains $_.OwningProcess } | Select-Object -First 1
    if ($taken) {
        $name = (Get-Process -Id $taken.OwningProcess -ErrorAction SilentlyContinue).ProcessName
        throw "Everything is installed, but another program ($name) uses the connection Iris needs (port $port). Close that program or restart the PC, then try again."
    }
    if ($running) { throw 'Everything is installed, but Iris is taking very long to start. Restart the PC, then open Iris again.' }
    $log = Get-Item -LiteralPath (Join-Path $Root 'voice-call.log') -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -ge $startedAt }
    $said = if ($log) { Get-Content -LiteralPath $log.FullName -Tail 40 -Encoding UTF8 -ErrorAction SilentlyContinue | Where-Object { $_ -match '^\S*(Error|Exception)\b' } | Select-Object -Last 1 }
    throw "Everything is installed, but Iris stopped while it was starting$(if ($said) { " ($said)" }). Restart the PC and try again."
}
# </start>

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
    if ($answering) {
        throw 'Iris is already running on this PC, probably in another Windows account. Sign out of that account (or restart the PC), then try again.'
    }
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
# <find-python>
if (-not $Python -and -not $DownloadPython -and (Get-Command py -ErrorAction SilentlyContinue)) {  # most PCs have no py
    $ErrorActionPreference = 'Continue'
    $found = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
    $ErrorActionPreference = 'Stop'
    if ($LASTEXITCODE -eq 0 -and $found -and (Test-Path -LiteralPath $found.Trim())) {
        $Python = $found.Trim()
        Step "Using Python 3.11 already on this PC"
    }
}
# </find-python>
# 2b. What there is to do, and the big downloads started straight away, side by side
$firstTime = -not (Test-Path -LiteralPath $marker)   # an update keeps pip: Iris is running from these files, and uv can't replace a file in use
# An update keeps the voice parts right too: their package list and models can change with a version.
$hadVoice = Test-Path -LiteralPath (Join-Path $venv 'Lib\site-packages\faster_whisper')
$hadGpu = Test-Path -LiteralPath (Join-Path $venv 'Lib\site-packages\nvidia\cublas')
if (-not $firstTime -and $hadVoice) {
    $Speech = $true
    if ($hadGpu) { $GpuSpeech = $true }
}
$pythonItem = Add-Work 'python' 20
$coreItem = Add-Work 'iris' $(if ($firstTime) { 400 } else { 60 })
$wantOllama = $Ollama -and -not (Get-Command ollama -ErrorAction SilentlyContinue)
$missing = @()
if ($Speech) {
    $speechItem = Add-Work 'voice' ($(if ($hadVoice) { 60 } else { 700 }) + $(if ($GpuSpeech -and -not $hadGpu) { 2200 } else { 0 }))
    $manifest = Get-Content -Raw (Join-Path $Source 'requirements\speech-models.json') | ConvertFrom-Json
    foreach ($model in $manifest.models) {
        $target = Join-Path $Root ($model.path -replace '/', '\')
        if ((Test-Path -LiteralPath $target) -and (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -eq $model.sha256) { continue }
        $missing += @{ model = $model; target = $target; item = (Add-Work 'voice' ([Math]::Max(1, $model.size / 1MB))) }
    }
}
if ($wantOllama) { $ollamaItem = Add-Work 'ai' 1950; $ollamaRun = Add-Work 'ai' 250 }
$startItem = Add-Work 'start' 40
$needMB = if ($firstTime) { 700 } else { 300 }
foreach ($item in $items) { $needMB += $item.weight * $(if ($item.part -eq 'ai') { 2 } else { 1.2 }) }
try { $freeMB = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Root))).AvailableFreeSpace / 1MB } catch { $freeMB = $null }
if ($null -ne $freeMB -and $freeMB -lt $needMB) {
    throw "Not enough free space: this needs about $([Math]::Ceiling($needMB / 1024)) GB and this drive has $([Math]::Round($freeMB / 1024, 1)) GB. Free some space (Windows Settings, System, Storage), or choose fewer parts, then try again."
}
New-Item -ItemType Directory -Force -Path $cache | Out-Null
Show-Progress
if ($wantOllama) {
    Step 'Downloading Ollama''s installer (ollama.com, about 1.95 GB) while the rest is set up'
    $ollamaDownload = Start-Download $ollamaItem 'https://ollama.com/download/OllamaSetup.exe' (Join-Path $cache 'OllamaSetup.exe') 1950MB
}
if (-not $ModelSource) {
    foreach ($one in $missing) {
        Step "Downloading $($one.model.path) ($([math]::Round($one.model.size / 1MB)) MB; $($one.model.licence))"
        $one.download = Start-Download $one.item $one.model.url "$($one.target).new" $one.model.size
    }
}

if (-not $Python) {
    $Python = Join-Path $Root 'python311\python.exe'
    if (-not (Test-Path -LiteralPath $Python)) {
        Step 'Downloading Python 3.11 (nuget.org)'
        $download = Join-Path $cache 'python.nupkg'
        Wait-Download (Start-Download $pythonItem $PythonPackage $download 12MB) 'Python'
        $hash = (Get-FileHash $download -Algorithm SHA256).Hash
        if ($hash -ne $PythonSha256) { Remove-Item -LiteralPath $download; throw "The Python download doesn't match its checksum ($hash)." }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $unpacked = Join-Path $cache 'python'
        if (Test-Path -LiteralPath $unpacked) { Remove-Item -LiteralPath $unpacked -Recurse -Force }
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

Complete-Work $pythonItem

# 3. The environment and Iris's packages
$uv = ''
if ($firstTime) {
    try {
        $wheel = Join-Path $cache 'uv.zip'
        Wait-Download (Start-Download @{ done = 0.0 } $UvPackage $wheel 16MB) 'uv'
        if ((Get-FileHash -LiteralPath $wheel -Algorithm SHA256).Hash -ne $UvSha256) { Remove-Item -LiteralPath $wheel -Force; throw "it doesn't match its checksum" }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($wheel)
        try {
            $entry = $zip.Entries | Where-Object { $_.FullName -like '*.data/scripts/uv.exe' } | Select-Object -First 1
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $cache 'uv.exe'), $true)
        } finally { $zip.Dispose() }
        $uv = Join-Path $cache 'uv.exe'
        Get-ChildItem Env: | Where-Object { $_.Name -like 'UV_*' } | ForEach-Object { Remove-Item "Env:$($_.Name)" }  # this set-up's own settings only
    } catch { Step "The fast installer isn't available ($($_.Exception.Message.Trim())): using pip" }
}
if (-not (Test-Path -LiteralPath (Join-Path $venv 'Scripts\python.exe'))) {
    Step 'Creating the Python environment'
    if ($uv) { Invoke-Native $Python @('-m', 'venv', '--without-pip', $venv) } else { Invoke-Native $Python @('-m', 'venv', $venv) }
}
$venvPython = Join-Path $venv 'Scripts\python.exe'
# <venv-repair>
# The environment points at the Python it was made from. When that Python has been removed from the PC, point it at this one.
$ErrorActionPreference = 'Continue'
& $venvPython -c 'pass' 2>&1 | Out-Null
$works = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'
if (-not $works) {
    Step 'Repairing the Python environment'
    Invoke-Native $Python @('-m', 'venv', '--upgrade', '--without-pip', $venv)
}
# </venv-repair>
Step 'Installing Iris''s packages (PyPI, exact versions)'
# pip and setuptools: what "python -m venv" would have put there (Iris Live's set-up uses pip)
Install-Packages 'Iris''s packages' @(Join-Path $Source 'requirements\core.txt') $coreItem 0 370 @('pip==24.0', 'setuptools==65.5.0')

# 3b. Voice (optional): its packages, then its models, each checked against the pinned SHA-256
if ($Speech) {
    Step "Installing the voice packages (PyPI, exact versions)$(if ($GpuSpeech) { ', with the NVIDIA voice libraries (about 2.2 GB)' })"
    $lists = @(Join-Path $Source 'requirements\speech.txt')
    if ($GpuSpeech) { $lists += Join-Path $Source 'requirements\gpu-speech.txt' }
    Install-Packages 'The voice packages' $lists $speechItem 370 ($speechItem.weight - 40) @()
    foreach ($one in $missing) {
        $model = $one.model; $target = $one.target; $partial = "$target.new"
        if ($ModelSource) {
            Step "Copying $($model.path)"
            New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
            Copy-Item -LiteralPath (Join-Path $ModelSource ($model.path -replace '/', '\')) -Destination $partial -Force
        } else { Wait-Download $one.download "The voice file $($model.path)" }
        $hash = (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash
        if ($hash -ne $model.sha256) {
            Remove-Item -LiteralPath $partial -Force
            throw "$($model.path) doesn't match its checksum (got $hash). Nothing was replaced."
        }
        Move-Item -LiteralPath $partial -Destination $target -Force
        Complete-Work $one.item
    }
}

# 3c. Ollama (optional): the official installer, checked by its code signature (it changes with every release)
if ($Ollama) {
    if (-not $wantOllama) {
        Step 'Ollama is already installed'
    } else {
        $setup = Join-Path $cache 'OllamaSetup.exe'
        Wait-Download $ollamaDownload 'Ollama'
        $check = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Source 'scripts\check-signature.ps1') `
            -Path $setup -Publisher 'Ollama Inc.'
        if ($LASTEXITCODE -ne 0) { Remove-Item -LiteralPath $setup -Force; throw "Ollama's installer was not run: $check" }
        Step "Installing Ollama ($check)"
        # Not -Wait: Ollama's installer starts the Ollama tray app and server when it finishes, and -Wait also waits for those
        # children, which never exit (the set-up step hung for 25+ minutes on a clean VM). Wait for the installer process only.
        $process = Start-Process $setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/SP-' -PassThru
        $null = $process.Handle
        for ($i = 0; $i -lt 900 -and -not $process.WaitForExit(1000); $i++) { $ollamaRun.done = [Math]::Min(0.95, $i / 120); Show-Progress }
        if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue; throw "Ollama's installer did not finish within 15 minutes." }
        Remove-Item -LiteralPath $setup -Force -ErrorAction SilentlyContinue
        if ($process.ExitCode -ne 0) { throw "Ollama's installer stopped (exit $($process.ExitCode))." }
        Complete-Work $ollamaRun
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
    try {
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
            -Settings $settings -Force -ErrorAction Stop | Out-Null
    } catch {
        throw "Windows didn't let Iris start by itself when you sign in ($($_.Exception.Message.Trim())). On a work or school PC, ask the person who manages it to allow scheduled tasks for your account."
    }
    # Two sign-in tasks would start two servers: drop the pre-rename one now that the new one exists.
    if (Get-ScheduledTask -TaskName $OldTaskName -ErrorAction SilentlyContinue) {
        try { Unregister-ScheduledTask -TaskName $OldTaskName -Confirm:$false -ErrorAction Stop }
        catch { Write-Warning "The old task $OldTaskName could not be removed ($($_.Exception.Message.Trim())); remove it in Task Scheduler." }
    }
}

$startItem.done = 0.3; Show-Progress

# 6. The marker that makes this folder ours (and lets the next run update it)
$info = @{ version = (Get-Date -Format 'yyyy.MM.dd.HHmm'); python = $Python; task = (-not $NoTask) }
$info | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding utf8
Remove-Item -LiteralPath $started -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath $cache -Recurse -Force -ErrorAction SilentlyContinue

# 7. Start and check
if (-not $NoStart) {
    Step 'Starting Iris'; $startedAt = Get-Date
    if ($NoTask) { Start-Process $pythonw -ArgumentList "`"$main`"" -WorkingDirectory $server }
    else { Start-ScheduledTask -TaskName $TaskName }
    Wait-Iris $startItem
}
Show-Progress -Finished
Write-Output "Iris is installed in $Root."
