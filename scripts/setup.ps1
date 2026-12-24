param([switch]$DownloadModel, [switch]$DownloadSpeechModel, [switch]$TamilVoice, [switch]$EnableMonitor, [switch]$InstallScrcpy)
# Idempotent setup for local Iris. Safe to re-run. Runs as your normal user; nothing needs Administrator.
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal'
$venv = Join-Path $root 'venv'
$python = Join-Path $venv 'Scripts/python.exe'
New-Item -ItemType Directory -Force $root | Out-Null
if (-not (Test-Path -LiteralPath $python)) {
    . (Join-Path $PSScriptRoot 'find-python.ps1')
    & (Find-Python311 -SkipIris) -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Python environment creation failed.' }
}
$packages = @(
    'openjarvis[server]==1.0.4', 'pystray==0.19.5', 'Pillow', 'faster-whisper==1.2.1', 'sounddevice==0.5.3',
    'psutil==7.2.2', 'pywinauto==0.6.9', 'pywin32==312', 'pypdf==7.1.1', 'python-docx==1.2.0', 'openpyxl==3.1.5',
    'python-pptx==1.0.2', 'ddgs==9.16.1'
)
& $python -m pip --isolated --disable-pip-version-check install --index-url https://pypi.org/simple @packages
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
$settings = Join-Path $env:USERPROFILE '.openjarvis/config.toml'
if (Test-Path -LiteralPath $settings) {
    Copy-Item -LiteralPath $settings -Destination ("$settings.bak-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
if ($TamilVoice) {
    # Meta's MMS Tamil voice (facebook/mms-tts-tam) is licensed CC BY-NC 4.0: non-commercial use only.
    Write-Host 'The Tamil voice (facebook/mms-tts-tam) is licensed CC BY-NC 4.0: personal, non-commercial use only.'
    Write-Host 'Without it, Iris still speaks Tamil replies with the fallback voice.'
    & $python -c "import sys; from huggingface_hub import snapshot_download as d; d('facebook/mms-tts-tam', local_dir=sys.argv[1])" (Join-Path $root 'tts\mms-tam')
    if ($LASTEXITCODE -ne 0) { throw 'Tamil voice download failed.' }
}
if ($DownloadSpeechModel) {
    # Speech (jarvis_core/speech.py): Whisper large-v3-turbo (GPU via cuBLAS/cuDNN wheels, CPU fallback),
    # Kokoro (English voice). Whisper base stays as the fallback recognizer. The Tamil voice (Meta MMS) is
    # non-commercial and comes only with -TamilVoice.
    & $python -m pip --disable-pip-version-check install kokoro-onnx==0.6.1 transformers nvidia-cublas-cu12 'nvidia-cudnn-cu12>=9,<10'
    & $python -m pip --disable-pip-version-check install torch --index-url https://download.pytorch.org/whl/cpu
    if ($LASTEXITCODE -ne 0) { throw 'Speech package installation failed.' }
    $speechModel = Join-Path $root 'speech-model'
    & $python -c "import sys; from faster_whisper.utils import download_model; download_model('base', output_dir=sys.argv[1])" $speechModel
    & $python -c "import sys; from huggingface_hub import snapshot_download as d; d('dropbox-dash/faster-whisper-large-v3-turbo', local_dir=sys.argv[1], allow_patterns=['*.json','model.bin'])" (Join-Path $root 'speech-model-turbo')
    $kokoro = Join-Path $root 'tts\kokoro'
    New-Item -ItemType Directory -Force $kokoro | Out-Null
    foreach ($file in 'kokoro-v1.0.onnx', 'voices-v1.0.bin') {
        Invoke-WebRequest "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/$file" -OutFile (Join-Path $kokoro $file)
    }
    if ($LASTEXITCODE -ne 0) { throw 'Offline speech model download failed.' }
}
if ($DownloadModel) {
    $env:OLLAMA_HOST = '127.0.0.1:11436'
    ollama pull qwen3.5:9b
    if ($LASTEXITCODE -ne 0) { throw 'Ollama model download failed. Start the dashboard or serve-local-ollama.ps1 first.' }
}
if ($InstallScrcpy) {
    winget install --id Genymobile.scrcpy --exact --source winget --accept-package-agreements
}
& $python -m unittest discover -s (Join-Path $PSScriptRoot '../tests')
if ($LASTEXITCODE -ne 0) { throw 'Local tests failed.' }
if ($EnableMonitor) { & (Join-Path $PSScriptRoot 'monitor.ps1') Start }
Write-Output ''
Write-Output 'Setup complete. Start Iris with:'
Write-Output '  .\scripts\dashboard.ps1                 dashboard, tray, voice and approvals'
Write-Output '  .\scripts\jarvis.ps1                    interactive terminal'
Write-Output '  .\scripts\monitor.ps1 Start             background reminders, watches and Claude alerts'
Write-Output '  .\scripts\remote-call.ps1 Enable        talk to Iris from your phone over Tailscale'
