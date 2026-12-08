<#
.SYNOPSIS
  Builds the owner's Android APK with the "Hey Iris" wake model bundled (docs/release/HEY_IRIS_WAKE_MODEL_SWAP.md).

.DESCRIPTION
  The wake model is a build-time input, never in git: this passes
  -PirisWakeModel=%LOCALAPPDATA%\OpenJarvisLocal\wake-training\models\hey_iris_current.onnx to Gradle.
  Swapping to a better model is the whole procedure:
      Copy-Item <new model>.onnx "$env:LOCALAPPDATA\OpenJarvisLocal\wake-training\models\hey_iris_current.onnx" -Force
      .\scripts\build-android-iris.ps1
  The model must be exactly 7,406,175 bytes (Gradle refuses anything else). The script prints the APK path and the
  SHA-256 of the bundled model (the same value Wake word check shows in the app), and it never installs anything.

.PARAMETER Model
  Another model file instead of hey_iris_current.onnx.
.PARAMETER Task
  The Gradle task, default assembleFast (the not-debuggable build for the owner's phone, see AGENTS.md).
#>
param(
    [string]$Model = (Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\wake-training\models\hey_iris_current.onnx'),
    [string]$Task = 'assembleFast'
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $Model -PathType Leaf)) {
    throw "No Hey Iris model at $Model. Copy the model there (Copy-Item <model>.onnx '$Model') or pass -Model <path>."
}
$item = Get-Item -LiteralPath $Model
if ($item.Length -ne 7406175) { throw "$Model has $($item.Length) bytes, not the 7,406,175 of a Hey Iris model." }
$sha = (Get-FileHash -LiteralPath $Model -Algorithm SHA256).Hash
Write-Output "Hey Iris model: $Model"
Write-Output "SHA-256: $sha"

Push-Location (Join-Path $repo 'android')
try {
    $ErrorActionPreference = 'Continue'
    .\gradlew.bat $Task "-PirisWakeModel=$Model" 2>&1 | ForEach-Object { "$_" }
    $code = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($code -ne 0) { throw "gradle $Task failed ($code)" }
} finally { Pop-Location }

$buildRoot = if ($env:JARVIS_ANDROID_BUILD_DIR) { $env:JARVIS_ANDROID_BUILD_DIR } else { Join-Path $env:LOCALAPPDATA 'OpenJarvisLocal\android-build' }
$variant = if ($Task -match 'Fast') { 'fast' } elseif ($Task -match 'Release') { 'release' } else { 'debug' }
$apk = Get-ChildItem (Join-Path $buildRoot "app\outputs\apk\$variant\*.apk") | Sort-Object LastWriteTime -Descending | Select-Object -First 1
Write-Output "APK: $($apk.FullName)"
Write-Output "Bundled model SHA-256: $sha (shown in Settings > Wake word check)."
Write-Output 'Install it yourself when ready (adb install -r, then cmd package compile -m speed -f com.jarvis.local, see AGENTS.md).'
